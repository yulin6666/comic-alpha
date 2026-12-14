"""Hosted verification integration tests. No outbound email, checkout or model requests."""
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
import email_verification as mail
import google_login


class EmailVerificationTests(unittest.TestCase):
    send = '/api/auth/email/send'
    verify = '/api/auth/email/verify'
    checkout = '/api/payments/checkout'
    password = 'test-password-123456'

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        env = patch.dict(os.environ, {
            'PANELPLAY_MODE':'hosted', 'PANELPLAY_PUBLIC_URL':'http://localhost',
            'PANELPLAY_DATA_DIR':str(self.root), 'PANELPLAY_STRIPE_MODE':'disabled',
            'PANELPLAY_SESSION_SECRET':'s'*40, 'PANELPLAY_ADMIN_PASSWORD':'admin-password-test',
            'OPENAI_API_KEY':'fake-only', 'PANELPLAY_EMAIL_VERIFICATION':'required',
            'RESEND_API_KEY':'fake-resend-secret', 'PANELPLAY_EMAIL_FROM':'PanelPlay <verify@example.test>',
            'GOOGLE_CLIENT_ID':'test.apps.googleusercontent.com', 'GOOGLE_CLIENT_SECRET':'stub',
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.app = app.create_app()
        self.a, self.b = self.app.test_client(), self.app.test_client()
        mock = patch.object(mail.requests, 'post')
        self.http = mock.start()
        self.addCleanup(mock.stop)
        self.http.return_value.status_code = 200
        self.http.return_value.json.return_value = {'id':'sent'}

    def post(self, client, path, **body):
        csrf = client.get('/api/config').json['csrfToken']
        return client.post(path, json=body, headers={'X-CSRF-Token':csrf})

    def register(self, client, address='reader@example.test'):
        r = self.post(client, '/api/auth/register', name='Reader', email=address, password=self.password)
        self.assertEqual(r.status_code, 201, r.json)
        return r.json['user']

    def issue(self, client, number=123):
        with patch.object(mail.secrets, 'randbelow', return_value=number):
            response = self.post(client, self.send)
        self.assertEqual(response.status_code, 200, response.json)
        payload = self.http.call_args.kwargs['json']
        self.assertEqual(self.http.call_args.args[0], 'https://api.resend.com/emails')
        self.assertFalse(self.http.call_args.kwargs['allow_redirects'])
        code = re.search(r'\b[0-9]{6}\b', payload['text'])[0]
        self.assertNotIn(code, response.text)
        self.assertNotIn('fake-resend-secret', response.text)
        return code

    def test_guards_before_compute_checkout_and_verification_preserves_600(self):
        self.assertEqual(self.post(self.a, self.send).status_code, 401)
        user = self.register(self.a)
        self.assertTrue(user['emailVerificationRequired'])
        self.assertFalse(user['emailVerified'])
        self.assertEqual(self.a.post(self.send).status_code, 403)
        self.assertEqual(self.a.post(self.verify, json={'code':'123456'}).status_code, 403)
        self.assertEqual(self.a.get('/api/account').status_code,403)
        self.assertEqual(self.a.get('/api/catalog').status_code,200)
        with patch.object(app.generation, 'start') as generate, patch.object(app.payments, 'checkout', return_value={'ok':True}) as checkout:
            for path in [self.checkout, '/api/productions/pc_1/generate', '/api/episode/cast', '/api/stories/cheap-ex/cast']:
                response = self.post(self.a, path)
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json['code'], 'email_verification_required')
            self.assertEqual(self.post(self.a, '/api/productions/pc_1/rewrite').status_code, 404)
            generate.assert_not_called()
            checkout.assert_not_called()
            self.assertEqual(self.a.get('/api/productions').status_code, 403)
            with patch.object(app.payments, 'sync', return_value={'ok':True}) as sync:
                self.assertEqual(self.post(self.a, '/api/payments/orders/test/sync').status_code, 403)
                sync.assert_not_called()
            code = self.issue(self.a)
            self.assertEqual(code, '000123')
            self.assertEqual(self.http.call_args.kwargs['json']['to'], ['reader@example.test'])
            with auth.database() as db:
                challenge = db.execute('SELECT * FROM email_codes').fetchone()
                self.assertEqual(len(challenge['digest']), 64)
                self.assertNotIn(code, tuple(challenge))
            self.assertEqual(self.post(self.a, self.verify, code=code).status_code, 200)
            self.assertEqual(self.post(self.a, self.verify, code=code).status_code, 400)
            self.assertEqual(self.post(self.a, self.send).status_code, 409)
            self.assertEqual(self.post(self.a, self.checkout).status_code, 200)
            checkout.assert_called_once()
        self.assertEqual(self.a.get('/api/account').json['balance'],600)
        self.post(self.a, '/api/auth/logout')
        login = self.post(self.a, '/api/auth/login', email=user['email'], password=self.password)
        self.assertTrue(login.json['user']['emailVerified'])
        self.assertFalse(login.json['user']['emailVerificationRequired'])

    def test_account_binding_expiry_resend_and_attempt_limits(self):
        self.register(self.a)
        self.register(self.b, 'other@example.test')
        old = self.issue(self.a)
        self.assertEqual(self.post(self.b, self.verify, code=old).status_code, 400)
        self.assertEqual(self.post(self.a, self.send).status_code, 429)
        with auth.database() as db:
            db.execute('UPDATE email_sends SET created=created-61')
        new = self.issue(self.a, 234)
        self.assertEqual(self.post(self.a, self.verify, code=old).status_code, 400)
        for _ in range(3):
            self.assertEqual(self.post(self.a, self.verify, code='999999').status_code, 400)
        self.assertEqual(self.post(self.a, self.verify, code='999999').status_code, 429)
        self.assertEqual(self.post(self.a, self.verify, code=new).status_code, 400)
        other = self.issue(self.b)
        with auth.database() as db:
            db.execute('UPDATE email_codes SET expires=0')
        self.assertEqual(self.post(self.b, self.verify, code=other).status_code, 400)

    def test_legacy_login_history_and_google_link(self):
        with patch.dict(os.environ, {'PANELPLAY_EMAIL_VERIFICATION':'disabled'}):
            legacy = self.register(self.a)
            self.assertFalse(legacy['emailVerificationRequired'])
            self.assertEqual(self.post(self.a, self.send).status_code, 404)
            before = self.a.get('/api/account').json
            self.post(self.a, '/api/auth/logout')
        self.assertEqual(self.post(self.a, '/api/auth/login', email=legacy['email'], password=self.password).status_code, 200)
        self.assertEqual(self.a.get('/api/account').status_code, 403)
        self.assertEqual(self.post(self.a, self.checkout).status_code, 403)
        self.assertEqual(self.a.get('/api/productions/pc_1/files/page-1.png').status_code,403)
        self.assertEqual(self.post(self.a, '/api/auth/logout').status_code, 200)
        with patch.dict(os.environ, {'PANELPLAY_EMAIL_VERIFICATION':'disabled'}):
            self.assertEqual(self.post(self.a, '/api/auth/login', email=legacy['email'], password=self.password).status_code, 200)
            self.assertEqual(self.a.get('/api/account').json,before)
        claims = {'sub':'test-subject','name':'Test','email':'google@example.test'}
        with patch.object(google_login, 'consume', return_value={'target_user':None,'return_to':'/#profile'}), \
                patch.object(google_login, 'verified_claims', return_value=claims):
            self.assertEqual(self.b.get('/auth/google/callback').status_code, 302)
        self.assertTrue(self.b.get('/api/auth/me').json['user']['emailVerified'])
        with patch.object(app.payments, 'checkout', return_value={'ok':True}):
            self.assertEqual(self.post(self.b, self.checkout).status_code, 200)
        with auth.database() as db:
            db.execute("UPDATE oauth_identities SET email='different@example.test'")
        self.assertEqual(self.post(self.b, self.checkout).status_code, 403)
        self.http.assert_not_called()

    def test_transport_failure_does_not_leak_response_or_leave_a_valid_code(self):
        self.register(self.a)
        self.http.side_effect = mail.requests.Timeout('private upstream content')
        result = self.post(self.a, self.send)
        self.assertEqual(result.status_code, 503)
        self.assertNotIn('private upstream content', result.text)
        with auth.database() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM email_codes').fetchone()[0], 0)
        self.assertEqual(self.post(self.a, self.checkout).status_code, 403)
        self.register(self.b, 'second@example.test')
        with patch.dict(os.environ, {'RESEND_API_KEY':''}):
            self.assertEqual(self.post(self.b, self.send).status_code, 503)
            self.assertEqual(self.post(self.b, self.checkout).status_code, 403)
        self.http.assert_called_once()

    def test_missing_delivery_settings_refuse_required_startup_only(self):
        for name, value in [('RESEND_API_KEY', ''), ('PANELPLAY_EMAIL_FROM', ''), ('PANELPLAY_EMAIL_FROM', 'bad')]:
            with self.subTest(name=name, value=value), patch.dict(os.environ, {name:value}):
                with self.assertRaisesRegex(ValueError, name):
                    app.create_app()
                with patch.dict(os.environ, {'PANELPLAY_EMAIL_VERIFICATION':'disabled'}):
                    self.assertEqual(app.create_app().test_client().get('/api/health').status_code, 200)
        with patch.dict(os.environ, {'PANELPLAY_EMAIL_VERIFICATION':'typo'}):
            with self.assertRaisesRegex(ValueError, 'PANELPLAY_EMAIL_VERIFICATION'):
                app.create_app()

    def test_hourly_limits_are_durable(self):
        user = self.register(self.a)
        with auth.database() as db:
            db.executemany('INSERT INTO email_sends VALUES (?,?,?)',
                           [(user['id'], 'source', int(time.time())-120)] * 4)
        self.assertEqual(self.post(self.a, self.send).status_code, 429)
        self.http.assert_not_called()
