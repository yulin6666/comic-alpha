"""Deletion requests are review-only, account-scoped, and never destructive."""
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
import app
import auth
import google_login


class AccountDeletionTests(unittest.TestCase):
    endpoint = '/api/account/deletion-request'
    password = 'fixture-password-123'

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        env = patch.dict(os.environ, {
            'PANELPLAY_MODE':'hosted', 'PANELPLAY_PUBLIC_URL':'http://localhost',
            'PANELPLAY_DATA_DIR':self.temp.name, 'PANELPLAY_STRIPE_MODE':'disabled',
            'PANELPLAY_SESSION_SECRET':'s'*40, 'PANELPLAY_ADMIN_PASSWORD':'admin-password-test',
            'OPENAI_API_KEY':'dummy', 'GOOGLE_CLIENT_ID':'test.apps.googleusercontent.com',
            'GOOGLE_CLIENT_SECRET':'stub-oauth-secret',
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.application = app.create_app()
        self.a = self.application.test_client()
        self.b = self.application.test_client()

    def send(self, client, body, path=None, method='POST'):
        token = client.get('/api/config').json['csrfToken']
        return client.open(path or self.endpoint, method=method, json=body, headers={'X-CSRF-Token':token})

    def register(self, client, email):
        response = self.send(client, {'email':email, 'name':'Test', 'password':self.password},
                             '/api/auth/register')
        self.assertEqual(response.status_code, 201)
        return client.get('/api/account').json['spaceId']

    def admin(self):
        client = self.application.test_client()
        page = client.get('/admin/login')
        token = re.search(r'name="csrf" value="([^"]+)"', page.text).group(1)
        login = client.post('/admin/login', data={'password':'admin-password-test', 'csrf':token})
        self.assertEqual(login.status_code, 302)
        return client

    def test_confirmation_and_authorization(self):
        body = {'password':self.password, 'confirmation':'DELETE'}
        self.assertEqual(self.a.post(self.endpoint, json=body).status_code, 401)
        self.register(self.a, 'a@example.test')
        self.assertEqual(self.a.post(self.endpoint, json=body).status_code, 403)
        for wrong in ({}, {'password':self.password}, {'confirmation':'DELETE', 'password':'bad'}):
            self.assertEqual(self.send(self.a, wrong).status_code, 400)
        self.assertEqual(auth.pending_deletions(), [])

    def test_request_is_idempotent_private_reversible_and_does_not_touch_files_or_credits(self):
        space = self.register(self.a, 'a@example.test')
        other = self.register(self.b, 'b@example.test')
        self.send(self.a, {}, '/api/account/recovery-key')
        ledger = self.root/'visitors'/space/'player-account.json'
        value = json.loads(ledger.read_text())
        value.update(reservations={'busy-job':{'count':1}}, stripePurchases={'a-purchase':3000})
        ledger.write_text(json.dumps(value))
        files = [ledger, self.root/'visitors'/other/'player-account.json']
        for workspace in (space, other):
            photo = self.root/'visitors'/workspace/'productions'/'pc_test'/'private.png'
            photo.parent.mkdir(parents=True)
            photo.write_bytes(b'fixture')
            files.append(photo)
        order = self.root/'payment-orders'/'fixture.json'
        order.parent.mkdir()
        order.write_text(json.dumps({'owner':space, 'status':'partially_refunded'}))
        files.append(order)
        originals = [f.read_bytes() for f in files]
        body = {'confirmation':'DELETE', 'password':self.password, 'workspace':other}
        response = self.send(self.a, body)
        self.assertEqual(response.status_code, 202)
        pending = response.json['pending']
        self.assertEqual(self.send(self.a, body).json['pending'], pending)
        self.assertEqual(self.a.get('/api/account').json['deletionRequest']['pending'], pending)
        self.assertIsNone(self.b.get('/api/account').json['deletionRequest']['pending'])
        self.assertEqual(self.b.get('/admin').status_code, 302)
        admin = self.admin()
        page = admin.get('/admin').text
        self.assertIn(pending['id'], page)
        self.assertEqual(auth.pending_deletions()[0]['workspace'], space)
        cancel = {'confirmation':'CANCEL', 'password':self.password, 'requestId':pending['id']}
        self.assertEqual(self.send(self.b, cancel, method='DELETE').status_code, 409)
        self.assertEqual(self.a.delete(self.endpoint, json=cancel).status_code, 403)
        self.assertEqual(self.send(self.a, cancel, method='DELETE').status_code, 200)
        self.assertNotIn(pending['id'], admin.get('/admin').text)
        self.assertEqual([f.read_bytes() for f in files], originals)

    def test_google_only_needs_recent_direct_sign_in_not_recovery_key(self):
        claims = {'sub':'test-subject','name':'Test','email':'google@example.test'}
        with patch.object(google_login, 'consume', return_value={'target_user':None,'return_to':'/#profile'}), \
                patch.object(google_login, 'verified_claims', return_value=claims):
            self.assertEqual(self.a.get('/auth/google/callback').status_code, 302)
        body = {'confirmation':'DELETE'}
        key = self.send(self.a, {}, '/api/account/recovery-key').json['recoveryKey']
        self.register(self.b, 'b@example.test')
        self.assertEqual(self.send(self.b, {'recoveryKey':key}, '/api/account/restore').status_code, 200)
        self.assertEqual(self.send(self.b, body).status_code, 403)
        self.assertEqual(self.send(self.a, body).status_code, 202)
        with self.a.session_transaction() as session:
            session['google_verified_at'] = int(time.time()) - 601
        self.assertEqual(self.send(self.a, body).status_code, 403)

    def test_revoked_session_cannot_request_deletion(self):
        self.register(self.a, 'a@example.test')
        def revoke(_hash, _password):
            with auth.database() as db:
                db.execute('DELETE FROM login_sessions')
            return True
        with patch.object(auth,'check_password_hash', side_effect=revoke):
            self.assertEqual(self.send(self.a, {'confirmation':'DELETE','password':self.password}).status_code, 401)
        self.assertEqual(auth.pending_deletions(), [])

    def test_public_report_still_checks_csrf_and_admin_escapes_untrusted_text(self):
        body = {'email':'reporter@example.test', 'details':'<script>alert(1)</script>'}
        self.assertEqual(self.a.post('/api/privacy/report', json=body).status_code, 403)
        response = self.send(self.a, body, '/api/privacy/report')
        self.assertEqual(response.status_code, 201)
        admin = self.admin()
        page = admin.get('/admin').text
        self.assertIn(response.json['reference'], page)
        self.assertNotIn(body['details'], page)
        self.assertIn('&lt;script&gt;', page)
        path = '/admin/privacy-reports/'+response.json['reference']+'/resolve'
        self.assertIn(path, page)
        self.assertEqual(self.a.post(path).status_code, 302)
        self.assertEqual(admin.post(path).status_code, 403)
        token = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        self.assertEqual(admin.post(path, data={'csrf':token}).status_code, 303)
        self.assertNotIn(response.json['reference'], admin.get('/admin').text)
        self.assertEqual(admin.post(path, data={'csrf':token}).status_code, 404)
