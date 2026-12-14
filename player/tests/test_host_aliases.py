import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
import app
import hosted_settings
import payments
from tenancy import visitor


class HostAliases(unittest.TestCase):
    old='https://comic-alpha-production.up.railway.app'
    new='https://castmycomic.com'

    def setUp(self):
        root=tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        env=patch.dict(os.environ, {
            'PANELPLAY_MODE':'hosted','PANELPLAY_DATA_DIR':root.name,
            'PANELPLAY_PUBLIC_URL':self.old,'PANELPLAY_ADDITIONAL_ORIGINS':self.new,
            'PANELPLAY_SESSION_SECRET':'s'*40,'PANELPLAY_ADMIN_PASSWORD':'admin-for-tests-not-real',
            'OPENAI_API_KEY':'unused','GOOGLE_CLIENT_ID':'fixture','GOOGLE_CLIENT_SECRET':'fixture',
            'PANELPLAY_STRIPE_MODE':'live','STRIPE_SECRET_KEY':'rk_live_fixturenotreal',
            'STRIPE_WEBHOOK_SECRET':'whsec_fixturenotreal'},clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.app=app.create_app()
        self.client=self.app.test_client()

    def test_alias_and_legacy_host_access(self):
        for host in (self.old,self.new,'https://healthcheck.railway.app'):
            self.assertEqual(self.client.get('/api/health',base_url=host).status_code,200)
        self.assertEqual(self.client.get('/',base_url='https://untrusted.example').status_code,403)
        response=self.client.get('/api/config',base_url=self.new,headers={'Origin':self.old})
        self.assertEqual(response.status_code,403)
        self.assertTrue(self.client.get('/api/config',base_url=self.old).json['googleEnabled'])
        self.assertFalse(self.client.get('/api/config',base_url=self.new).json['googleEnabled'])
        with patch.dict(os.environ,{'PANELPLAY_GOOGLE_ADDITIONAL_ORIGINS':self.new}):
            self.assertTrue(self.client.get('/api/config',base_url=self.new).json['googleEnabled'])

    def test_alias_not_taken_from_forwarded_host(self):
        with self.app.test_request_context('/',base_url=self.old,headers={'X-Forwarded-Host':'evil.example'}):
            self.assertEqual(hosted_settings.request_public_url(),self.old)

    def test_checkout_origin_remains_stable_on_retry(self):
        response={'id':'cs_live_fixture','url':'https://checkout.stripe.com/c/pay/example',
                  'livemode':True,'managed_payments':{'enabled':True}}
        with self.app.test_request_context('/',base_url=self.new),visitor('a'*32),patch.object(payments,'client') as stripe:
            create=stripe.return_value.v1.checkout.sessions.create
            create.return_value=response
            body={'pack':'starter','requestId':'a'*24}
            result=payments.checkout(body)
            params=create.call_args.args[0]
            self.assertTrue(params['success_url'].startswith(self.new+'/?checkout=success'))
            self.assertTrue(params['cancel_url'].startswith(self.new+'/?checkout=canceled'))
            self.assertEqual(payments._load(result['orderId'])['returnOrigin'],self.new)
        with self.app.test_request_context('/',base_url=self.old),visitor('a'*32),patch.object(payments,'client') as stripe:
            self.assertEqual(payments.checkout(body),result)
            stripe.return_value.v1.checkout.sessions.create.assert_not_called()
