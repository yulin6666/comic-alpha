"""Synthetic local admin requests only; no card provider or mail calls."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
import admin_dashboard
import app
import auth


class AdminDashboardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, {
            'PANELPLAY_MODE':'hosted', 'PANELPLAY_PUBLIC_URL':'http://localhost',
            'PANELPLAY_DATA_DIR':tmp.name, 'PANELPLAY_SESSION_SECRET':'s'*40,
            'PANELPLAY_ADMIN_PASSWORD':'admin-password-test', 'OPENAI_API_KEY':'dummy'
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.app = app.create_app()
        self.admin = self.app.test_client()
        page = self.admin.get('/admin/login')
        csrf = re.search('name="csrf" value="([^"]+)"', page.text)[1]
        result = self.admin.post('/admin/login', data={'csrf':csrf,'password':'admin-password-test'})
        self.assertEqual(result.status_code, 302)
        self.day = datetime.now(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)
        self.orders = self.root / 'payment-orders'
        self.orders.mkdir(exist_ok=True)

    def order(self, key, state='paid', age=0, **changes):
        order = dict(id=key*32, mode='live', hosted=True, amount=499, currency='usd',
                     status=state, owner='b'*32, credited=3000,
                     created=int((self.day-timedelta(days=age)).timestamp()),
                     checkoutUrl='secret-checkout', paymentIntent='private-intent')
        order.update(changes)
        (self.orders / (key*32 + '.json')).write_text(json.dumps(order))

    def test_private_counts_and_existing_workspaces(self):
        user = self.app.test_client()
        token = user.get('/api/config').json['csrfToken']
        response = user.post('/api/auth/register',headers={'X-CSRF-Token':token},
                             json={'name':'Reader','email':'private@example.test','password':'fixture-password-123'})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(user.get('/admin').status_code, 302)
        self.assertEqual(self.app.test_client().get('/admin').status_code, 302)
        with auth.database() as db:
            db.execute("INSERT INTO oauth_identities SELECT 'google', 'hidden-subject', id, email FROM users")
        empty = self.root / 'visitors' / ('e'*32)
        empty.mkdir(parents=True)
        (self.root / 'generation-limits.json').write_text(json.dumps({'days':{
            self.day.date().isoformat():dict(submittedPages=9,freeSubmittedPages=4,completedPages=7,failedPages=2)}}))
        page = self.admin.get('/admin')
        self.assertEqual(page.status_code, 200)
        self.assertIn('no-store',page.headers['Cache-Control'])
        self.assertIn('注册账号</span><strong>1</strong>',page.text)
        self.assertIn('1 已验证邮箱',page.text)
        self.assertIn('2 个工作区',page.text)
        self.assertIn('提交 4 / 6 页',page.text)
        self.assertIn('<td>9</td><td>4</td><td>7</td><td>2</td>',page.text)
        self.assertNotIn('private@example.test',page.text)
        self.assertNotIn('hidden-subject',page.text)
        self.assertFalse((empty / 'player-account.json').exists())

    def test_local_order_cohorts_and_redaction(self):
        self.order('a')
        self.order('b','open',credited=0)
        self.order('c','partially_refunded',6,credited=1500)
        self.order('d','refunded',7,credited=0)
        self.order('e','disputed',created=None,credited=0)
        self.order('f',mode='test')
        self.order('1',hosted=False)
        self.order('2',currency='eur')
        (self.orders / 'invalid.json').write_text('{')
        page = self.admin.get('/admin').text
        self.assertIn('今日</td><td>2</td><td>1</td><td>$4.99',page)
        self.assertIn('近 7 天</td><td>3</td><td>2</td><td>$9.98',page)
        self.assertIn('累计</td><td>5</td><td>4</td><td>$19.96</td><td>2</td><td>1</td><td>4,500',page)
        self.assertIn('未知的 1 笔',page)
        self.assertIn('统计不完整：2 条',page)
        for private in ['a'*32, 'secret-checkout', 'private-intent']:
            self.assertNotIn(private,page)

    def test_overflow_and_bad_usage_do_not_block_moderation(self):
        self.order('a')
        (self.root / 'generation-limits.json').write_text('{')
        with patch.object(admin_dashboard,'ORDER_LIMIT',0):
            page = self.admin.get('/admin')
        self.assertEqual(page.status_code,200)
        self.assertIn('扫描上限',page.text)
        self.assertNotIn('$4.99',page.text)
        self.assertIn('生成数据不可用',page.text)
        self.assertIn('Import a story',page.text)

    def test_live_bookmark_requires_admin_and_returns_only_to_fixed_path(self):
        anon = self.app.test_client()
        login = anon.get('/admin/live').location
        self.assertEqual(login, '/admin/login?next=live')
        for target, expected in [(login, '/admin/live'), ('/admin/login?next=https://other.test', '/admin')]:
            page = anon.get(target)
            csrf = re.search('name="csrf" value="([^"]+)"', page.text)[1]
            result = anon.post(target, data={'csrf':csrf,'password':'admin-password-test'})
            self.assertEqual(result.location, expected)
        self.assertIn('href="/admin/live"', self.admin.get('/admin').text)
        live = self.admin.get('/admin/live')
        self.assertEqual(live.status_code,200)
        self.assertIn('no-store',live.headers['Cache-Control'])
        self.assertIn('admin-dashboard.js', live.text)
        self.assertIn('id="admin-refresh"', live.text)
        self.assertNotIn('<form', live.text)

    def test_refresh_is_private_read_only_and_does_not_consume_admin_session(self):
        endpoint = '/admin/dashboard'
        headers = {'X-Admin-Dashboard':'1'}
        anon = self.app.test_client()
        self.assertEqual(anon.get(endpoint, headers=headers).status_code,401)
        self.assertEqual(self.admin.get(endpoint).status_code,403)
        self.assertEqual(self.admin.get(endpoint, headers={**headers,'Origin':'https://unrelated.test'}).status_code,403)
        with self.admin.session_transaction() as sess:
            sess['admin_import'] = {'title':'Previous upload', 'pages':1,'listed':False}
        with patch('storage.listing', side_effect=AssertionError('must not load comics')), \
                patch('account.public', side_effect=AssertionError('must not load all accounts')):
            before = self.admin.get(endpoint, headers=headers)
            self.order('a')
            after = self.admin.get(endpoint, headers=headers)
        self.assertNotIn('$4.99', before.text)
        self.assertIn('$4.99', after.text)
        self.assertIn('no-store', after.headers['Cache-Control'])
        self.assertNotIn('Set-Cookie', after.headers)
        self.assertNotIn('Previous upload', after.text)
        self.assertNotIn('<form', after.text)
        self.assertNotIn('csrf', after.text)
        self.assertIn('Previous upload', self.admin.get('/admin').text)
