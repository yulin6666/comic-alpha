"""Real authentication/session/ownership tests, with no model or Stripe traffic."""
import io,json,os,sys,tempfile,unittest,uuid
from pathlib import Path
from unittest.mock import patch
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
import app,auth,account,generation,storage
from tenancy import visitor

class AuthTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.env=patch.dict(os.environ,{'PANELPLAY_MODE':'local','PANELPLAY_DATA_DIR':self.temp.name,'PANELPLAY_STRIPE_MODE':'disabled','OPENAI_API_KEY':'PRIVATE-SERVER-KEY','PANELPLAY_IMAGE_MODEL':'gpt-image-2'},clear=True);self.env.start()
        self.app=app.create_app();self.a=self.app.test_client();self.b=self.app.test_client()
    def tearDown(self):self.env.stop();self.temp.cleanup()
    def post(self,client,path,body=None):
        csrf=client.get('/api/config').json['csrfToken']
        return client.post('/api/'+path,json=body or {},headers={'X-CSRF-Token':csrf})
    def register(self,client,email='a@example.test'):
        result=self.post(client,'auth/register',{'email':email,'name':'Reader','password':'my-private-password-123'})
        self.assertEqual(result.status_code,201,result.json);return result.json
    def login(self,client,email='a@example.test',secret='my-private-password-123'):
        return self.post(client,'auth/login',{'email':email,'password':secret})
    def test_public_preview_private_api_and_csrf(self):
        self.assertEqual(self.a.get('/api/health').status_code,200)
        self.assertFalse(self.a.get('/api/config').json['authenticated'])
        for path in ['/api/account','/api/productions','/api/productions/pc_fake','/api/account/recovery-key']:
            self.assertEqual(self.a.get(path).status_code,401)
        self.assertEqual(self.a.post('/api/auth/register',json={}).status_code,403)
        self.assertEqual(self.a.post('/api/payments/webhook',data=b'{}').status_code,503)
    def test_first_registration_binds_existing_local_data_without_ledger_changes(self):
        value=account.get();value.update(name='Existing reader',balance=12300,stripePurchases={'paid-before':3000});storage.atomic_json(account.path(),value)
        before=account.path().read_bytes();existing=Path(self.temp.name)/'productions'/'private-marker';existing.mkdir(parents=True)
        self.register(self.a)
        self.assertEqual(auth.find_user(email='a@example.test')['workspace'],'local')
        self.assertEqual(account.path().read_bytes(),before);self.assertTrue(existing.exists())
        self.assertEqual(self.a.get('/api/account').json['balance'],12300)
    def test_logout_revokes_copied_cookie_and_login_retains_balance(self):
        self.register(self.a);old=self.a.get_cookie('panelplay_session').value
        self.b.set_cookie('panelplay_session',old)
        self.assertEqual(self.b.get('/api/account').status_code,200)
        account.grant(600,'fixture')
        self.assertEqual(self.post(self.a,'auth/logout').status_code,200)
        self.assertEqual(self.a.get('/api/account').status_code,401)
        self.assertEqual(self.b.get('/api/account').status_code,401)
        self.assertEqual(self.login(self.a).status_code,200)
        ledger=self.a.get('/api/account').json;self.assertEqual(ledger['balance'],2100)
        self.assertEqual(sum(row['id']=='welcome' for row in ledger['history']),1)
        with auth.database() as db:stored=db.execute('SELECT password_hash FROM users').fetchone()[0]
        self.assertTrue(stored.startswith('scrypt:'));self.assertNotIn('my-private-password',stored)
    def test_separate_local_accounts_cannot_read_each_others_files_or_credits(self):
        self.register(self.a);self.register(self.b,'b@example.test')
        second=auth.find_user(email='b@example.test');self.assertNotEqual(second['workspace'],'local')
        account.grant(600,'fixture')
        self.assertEqual(self.a.get('/api/account').json['balance'],2100)
        self.assertEqual(self.b.get('/api/account').json['balance'],1500)
        identity='pc_'+uuid.uuid4().hex[:24];directory=storage.folder('productions',identity);directory.mkdir(parents=True)
        (directory/'male.png').write_bytes(b'private')
        self.assertEqual(self.b.get(f'/api/productions/{identity}/files/male.png').status_code,404)
        self.assertEqual(self.b.get('/api/productions/'+identity).status_code,404)
    def test_password_change_revokes_other_sessions_and_previous_password(self):
        self.register(self.a);self.assertEqual(self.login(self.b).status_code,200)
        changed=self.post(self.a,'auth/password',{'currentPassword':'my-private-password-123','newPassword':'another-password-456'})
        self.assertEqual(changed.status_code,200,changed.json)
        self.assertEqual(self.a.get('/api/account').status_code,200);self.assertEqual(self.b.get('/api/account').status_code,401)
        self.assertEqual(self.login(self.b).status_code,401)
        self.assertEqual(self.login(self.b,secret='another-password-456').status_code,200)
    def test_recovery_key_resets_password_and_does_not_reissue_welcome_credits(self):
        self.register(self.a);account.grant(900,'fixture')
        key=self.post(self.a,'account/recovery-key').json['recoveryKey']
        self.assertNotIn(key,account.path().read_text())
        reset=self.post(self.b,'auth/recover',{'recoveryKey':key,'newPassword':'recovered-password-789'})
        self.assertEqual(reset.status_code,200,reset.json)
        self.assertEqual(self.b.get('/api/account').json['balance'],2400)
        self.assertEqual(self.a.get('/api/account').status_code,401)
        self.assertEqual(self.login(self.a).status_code,401)
        self.assertEqual(self.login(self.a,secret='recovered-password-789').status_code,200)
        self.assertEqual(self.post(self.a,'auth/recover',{'recoveryKey':key,'newPassword':'unused-password-789'}).status_code,400)
    def test_validation_duplicate_casefolding_and_login_errors(self):
        self.register(self.a,'Reader@Example.Test')
        duplicate=self.post(self.b,'auth/register',{'email':'reader@example.test','name':'Reader','password':'another-password-123'})
        self.assertEqual(duplicate.status_code,409)
        self.assertEqual(self.login(self.b,'READER@example.test').status_code,200)
        self.assertEqual(self.login(self.b,'missing@example.test').status_code,401)
        self.assertEqual(self.post(self.a,'auth/password',{'currentPassword':'my-private-password-123','newPassword':'short'}).status_code,400)
    def test_browser_cannot_override_server_openai_or_obtain_settings(self):
        self.register(self.a)
        selected=generation.validate_settings({'provider':'codex','apiKey':'CLIENT-KEY','googleKey':'GOOGLE-KEY','baseUrl':'http://evil.test','model':'bad','quality':'high'})
        self.assertEqual(selected['provider'],'openai');self.assertEqual(selected['apiKey'],'PRIVATE-SERVER-KEY')
        self.assertEqual(selected['baseUrl'],'https://api.openai.com/v1');self.assertEqual(selected['model'],'gpt-image-2')
        payload=json.dumps(self.a.get('/api/config').json)+json.dumps(self.a.get('/api/account').json)
        for text in ['PRIVATE-SERVER-KEY','gpt-image-2','apiKey','imageSettings','preferences','hasGoogleKey']:self.assertNotIn(text,payload)
        with patch.dict(os.environ,{'OPENAI_API_KEY':''}):
            with self.assertRaisesRegex(ValueError,'temporarily unavailable'):generation.validate_settings({'apiKey':'CLIENT-KEY'})
        self.assertEqual(self.a.get('/api/account').json['balance'],1500)
        csrf=self.a.get('/api/config').json['csrfToken']
        self.assertEqual(self.a.patch('/api/account/preferences',headers={'X-CSRF-Token':csrf},json={'provider':'google'}).status_code,400)
    def test_missing_server_key_stops_before_charging_or_queuing(self):
        with patch.dict(os.environ,{'OPENAI_API_KEY':''}),patch.object(account,'reserve') as reserve,patch.object(generation.EXECUTOR,'submit') as submit:
            with self.assertRaisesRegex(ValueError,'temporarily unavailable'):generation.start('pc_not_loaded',{'apiKey':'client-supplied-key','pages':[0]})
            reserve.assert_not_called();submit.assert_not_called()
    def test_hosted_cookie_is_secure_when_origin_is_inferred_from_railway(self):
        with patch.dict(os.environ,{'PANELPLAY_MODE':'hosted','PANELPLAY_SESSION_SECRET':'s'*40,'PANELPLAY_ADMIN_PASSWORD':'admin-password-fixture','PANELPLAY_PUBLIC_URL':'','RAILWAY_PUBLIC_DOMAIN':'account.example.test'}):
            client=app.create_app().test_client()
            response=client.get('/api/config',base_url='https://account.example.test')
            self.assertEqual(response.status_code,200,response.json)
            cookie=client.get_cookie('panelplay_session',domain='account.example.test')
            self.assertTrue(cookie.secure);self.assertTrue(cookie.http_only);self.assertEqual(cookie.same_site,'Lax')
    def test_local_session_secret_survives_restart(self):
        self.register(self.a);cookie=self.a.get_cookie('panelplay_session').value
        restarted=app.create_app().test_client();restarted.set_cookie('panelplay_session',cookie)
        self.assertEqual(restarted.get('/api/account').status_code,200)

if __name__=='__main__':unittest.main()
