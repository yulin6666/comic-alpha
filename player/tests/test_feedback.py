"""Isolated API and admin feedback integration tests, no real user records."""
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
import app
import auth
import feedback


class FeedbackTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env=patch.dict(os.environ,dict(PANELPLAY_MODE='hosted',
            PANELPLAY_PUBLIC_URL='http://localhost',PANELPLAY_DATA_DIR=tmp.name,
            PANELPLAY_SESSION_SECRET='x'*40,PANELPLAY_ADMIN_PASSWORD='dummy-admin-password',
            OPENAI_API_KEY='fake-not-used',PANELPLAY_EMAIL_VERIFICATION='required',
            RESEND_API_KEY='fixture-unused',PANELPLAY_EMAIL_FROM='verify@example.test'),clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.app=app.create_app()
        self.user=self.app.test_client()
        self.admin=self.app.test_client()
        self.public=self.app.test_client()
        csrf=self.user.get('/api/config').json['csrfToken']
        # A direct fixture account avoids sending a real verification email.
        res=self.user.post('/api/auth/register',headers={'X-CSRF-Token':csrf},
                           json={'email':'reader@example.test','name':'Fixture','password':'fixture-password-1234'})
        self.assertEqual(res.status_code,201)
        self.csrf=res.json['csrfToken']
        self.assertTrue(res.json['user']['emailVerificationRequired'])
        self.uid=res.json['user']['id']
        page=self.admin.get('/admin/login')
        self.assertEqual(self.admin.post('/admin/login',data={
            'csrf':re.search('name="csrf" value="([^"]+)"',page.text)[1],
            'password':'dummy-admin-password'}).status_code,302)

    def submit(self,**changes):
        body=dict(category='suggestion',details='Here is a private idea\n<script>alert(1)</script>',requestId='a'*32)
        body.update(changes)
        return self.user.post('/api/feedback',json=body,headers={'X-CSRF-Token':self.csrf})

    def test_private_submission_review_and_escape(self):
        self.assertEqual(self.public.post('/api/feedback',json={}).status_code,401)
        self.assertEqual(self.user.post('/api/feedback',json={}).status_code,403)
        self.assertEqual(self.submit().status_code,201)
        self.assertEqual(self.submit().status_code,200)
        self.assertEqual(self.submit(details='Different payload').status_code,409)
        self.assertEqual(self.submit(requestId='b'*32).status_code,429)
        self.assertEqual(self.user.get('/admin/feedback').status_code,302)
        self.assertEqual(self.public.get('/admin/feedback').status_code,302)
        self.assertEqual(self.user.get('/api/feedback').status_code,405)
        inbox=self.admin.get('/admin/feedback')
        self.assertIn('reader@example.test',inbox.text)
        self.assertIn('&lt;script&gt;',inbox.text)
        self.assertNotIn('<script>alert(1)</script>',inbox.text)
        self.assertIn('no-store',inbox.headers['Cache-Control'])
        action=re.search(r'action="(/admin/feedback/[a-f0-9]+/review)"',inbox.text)[1]
        token=re.search(r'name="csrf" value="([^"]+)"',inbox.text)[1]
        self.assertEqual(self.admin.post(action).status_code,403)
        self.assertEqual(self.user.post(action,data={'csrf':self.csrf}).status_code,302)
        self.assertEqual(self.admin.post(action,data={'csrf':token}).status_code,303)
        self.assertNotIn('private idea',self.admin.get('/admin/feedback').text)
        self.assertIn('private idea',self.admin.get('/admin/feedback?status=reviewed').text)

    def test_bounds_forged_contact_and_deletion(self):
        self.assertEqual(self.submit(category='unsupported').status_code,400)
        self.assertEqual(self.submit(details='a'*1501).status_code,400)
        self.assertEqual(self.submit(email='forged@example.test').status_code,400)
        self.assertEqual(self.submit(details='📝'*4500).status_code,413)
        self.assertEqual(self.submit().status_code,201)
        with auth.database() as db:
            db.execute('DELETE FROM login_sessions WHERE user_id=?',(self.uid,))
            db.execute('DELETE FROM users WHERE id=?',(self.uid,))
        with feedback.database() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM account_feedback').fetchone()[0],0)
