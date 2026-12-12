"""Google OAuth with real SDK/ID-token verification and offline Google responses."""
import base64,hashlib,json,logging,os,sys,tempfile,time,unittest
from pathlib import Path
from urllib.parse import urlencode,urlsplit,parse_qs
from unittest.mock import patch
import rsa,requests
from google.auth import jwt,crypt
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
import app,auth,account,google_login,storage

class GoogleLoginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.public,cls.private=rsa.newkeys(2048)
        cls.signer=crypt.RSASigner.from_string(cls.private.save_pkcs1(),key_id='qa')
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.env=patch.dict(os.environ,{'PANELPLAY_MODE':'local','PANELPLAY_DATA_DIR':self.temp.name,'PANELPLAY_STRIPE_MODE':'disabled','GOOGLE_CLIENT_ID':'qa.apps.googleusercontent.com','GOOGLE_CLIENT_SECRET':'PRIVATE-GOOGLE-CLIENT-SECRET'},clear=True);self.env.start()
        self.app=app.create_app();self.a=self.app.test_client();self.b=self.app.test_client();self.requests=[]
    def tearDown(self):self.env.stop();self.temp.cleanup()
    def post(self,client,path,body=None):
        csrf=client.get('/api/config').json['csrfToken'];return client.post('/api/'+path,json=body or {},headers={'X-CSRF-Token':csrf})
    def start(self,client=None,body=None):
        result=self.post(client or self.a,'auth/google/start',body or {'returnTo':'#cast'})
        self.assertEqual(result.status_code,200,result.json)
        self.query=parse_qs(urlsplit(result.json['url']).query);return self.query['state'][0]
    def response(self,method,url,**kwargs):
        self.requests.append((method,url,kwargs));response=requests.Response();response.status_code=200;response.headers['Content-Type']='application/json';response.request=requests.Request(method,url,data=kwargs.get('data')).prepare();response.url=url
        if url=='https://oauth2.googleapis.com/token':
            body=kwargs.get('data',{})
            if isinstance(body,str):body={k:v[0] for k,v in parse_qs(body).items()}
            self.token_request=body;self.token_auth=kwargs.get('auth')
            value={'access_token':'PRIVATE-GOOGLE-ACCESS-TOKEN','token_type':'Bearer','expires_in':3600,'id_token':self.encoded}
        elif url=='https://www.googleapis.com/oauth2/v1/certs':value={'qa':self.public.save_pkcs1().decode()}
        else:raise AssertionError('Unexpected network request: '+url)
        response._content=json.dumps(value).encode();return response
    def finish(self,state,client=None,**overrides):
        claims={'iss':'https://accounts.google.com','aud':os.environ['GOOGLE_CLIENT_ID'],'sub':'google-subject-123','email':'reader@gmail.com','email_verified':True,'name':'Google Reader','iat':int(time.time())-1,'exp':int(time.time())+600,'nonce':self.query['nonce'][0]}
        claims.update(overrides);self.encoded=jwt.encode(self.signer,claims).decode()
        with patch.object(requests.sessions.Session,'request',side_effect=self.response):
            return (client or self.a).get('/auth/google/callback?'+urlencode({'state':state,'code':'PRIVATE-ONE-TIME-CODE'}))
    def signup_email(self,email='reader@gmail.com'):
        result=self.post(self.a,'auth/register',{'email':email,'name':'Existing Reader','password':'existing-password-123'})
        self.assertEqual(result.status_code,201,result.json);return result.json
    def test_sdk_authorization_uses_google_scopes_state_nonce_pkce_and_no_secret(self):
        state=self.start()
        self.assertEqual(self.query['client_id'],['qa.apps.googleusercontent.com'])
        self.assertEqual(self.query['redirect_uri'],['http://localhost/auth/google/callback'])
        self.assertEqual(self.query['access_type'],['online']);self.assertEqual(self.query['code_challenge_method'],['S256'])
        self.assertEqual(set(self.query['scope'][0].split()),set(google_login.SCOPES))
        self.assertNotIn('PRIVATE-GOOGLE-CLIENT-SECRET',json.dumps(self.query))
        with auth.database() as db:row=db.execute('SELECT * FROM google_flows').fetchone()
        expected=base64.urlsafe_b64encode(hashlib.sha256(row['verifier'].encode()).digest()).decode().rstrip('=')
        self.assertEqual(self.query['code_challenge'][0],expected);self.assertNotEqual(row['state_hash'],state)
    def test_callback_registers_then_signs_back_into_same_workspace_without_regrant(self):
        result=self.finish(self.start());self.assertEqual(result.location,'/#cast')
        user=self.a.get('/api/config').json['user'];self.assertTrue(user['googleLinked']);self.assertFalse(user['hasPassword'])
        account.grant(600,'fixture');self.assertEqual(self.a.get('/api/account').json['balance'],2100)
        self.assertEqual(self.token_auth.password,'PRIVATE-GOOGLE-CLIENT-SECRET');self.assertTrue(self.token_request['code_verifier'])
        self.post(self.a,'auth/logout');self.finish(self.start())
        self.assertEqual(self.a.get('/api/config').json['user']['id'],user['id']);self.assertEqual(self.a.get('/api/account').json['balance'],2100)
        raw=Path(self.temp.name,'auth.sqlite').read_bytes()
        for secret in ['PRIVATE-GOOGLE-CLIENT-SECRET','PRIVATE-GOOGLE-ACCESS-TOKEN','PRIVATE-ONE-TIME-CODE',self.encoded]:self.assertNotIn(secret.encode(),raw)
    def test_state_is_browser_bound_one_time_and_expires(self):
        state=self.start()
        with patch.object(requests.sessions.Session,'request') as network:
            self.b.get('/auth/google/callback?'+urlencode({'state':state,'code':'x'}));network.assert_not_called()
        self.assertFalse(self.b.get('/api/config').json['authenticated'])
        self.finish(state)
        with patch.object(requests.sessions.Session,'request') as network:
            self.a.get('/auth/google/callback?'+urlencode({'state':state,'code':'x'}));network.assert_not_called()
        self.post(self.a,'auth/logout');state=self.start()
        with auth.database() as db:db.execute('UPDATE google_flows SET expires=0')
        with patch.object(requests.sessions.Session,'request') as network:
            self.a.get('/auth/google/callback?'+urlencode({'state':state,'code':'x'}));network.assert_not_called()
    def test_signature_audience_issuer_time_nonce_and_verified_email_are_required(self):
        invalid=[{'aud':'attacker-client'},{'iss':'https://evil.test'},{'exp':int(time.time())-500},{'nonce':'wrong'},{'email_verified':False},{'sub':''}]
        for override in invalid:
            with self.subTest(override=override):
                result=self.finish(self.start(),**override);self.assertEqual(result.location,'/#login')
                self.assertFalse(self.a.get('/api/config').json['authenticated'])
        state=self.start();encoded=jwt.encode(self.signer,{'iss':'https://accounts.google.com','aud':os.environ['GOOGLE_CLIENT_ID'],'iat':int(time.time())-1,'exp':int(time.time())+600}).decode();parts=encoded.split('.');signature=bytearray(base64.urlsafe_b64decode(parts[2]+'=='));signature[0]^=1;parts[2]=base64.urlsafe_b64encode(signature).decode().rstrip('=');self.encoded='.'.join(parts)
        with patch.object(requests.sessions.Session,'request',side_effect=self.response):self.a.get('/auth/google/callback?'+urlencode({'state':state,'code':'code'}))
        self.assertFalse(self.a.get('/api/config').json['authenticated'])
    def test_google_identity_subject_survives_google_email_changes(self):
        self.finish(self.start());original=self.a.get('/api/config').json['user']['id']
        self.post(self.a,'auth/logout');self.finish(self.start(),email='new-name@gmail.com')
        self.assertEqual(self.a.get('/api/config').json['user']['id'],original)
        with auth.database() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM users').fetchone()[0],1)
    def test_existing_password_account_is_not_silently_linked_by_email(self):
        original=self.signup_email()['user']['id'];account.grant(600,'fixture');self.post(self.a,'auth/logout')
        result=self.finish(self.start());self.assertEqual(result.location,'/#login')
        config=self.a.get('/api/config').json;self.assertFalse(config['authenticated']);self.assertIn('password',config['oauthError'])
        with auth.database() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM oauth_identities').fetchone()[0],0)
        self.assertEqual(account.get()['balance'],2100)
        self.assertEqual(auth.find_user(email='reader@gmail.com')['id'],original)
    def test_explicit_link_requires_password_same_email_and_preserves_balance(self):
        original=self.signup_email()['user']['id'];account.grant(600,'fixture')
        self.assertEqual(self.post(self.a,'auth/google/start',{'link':True,'currentPassword':'wrong'}).status_code,400)
        state=self.start(body={'link':True,'currentPassword':'existing-password-123','returnTo':'#profile'})
        self.assertEqual(self.finish(state,email='different@gmail.com').location,'/#profile')
        state=self.start(body={'link':True,'currentPassword':'existing-password-123','returnTo':'#profile'})
        self.assertEqual(self.finish(state).location,'/#profile');self.assertTrue(self.a.get('/api/config').json['user']['googleLinked'])
        self.post(self.a,'auth/logout');self.finish(self.start())
        self.assertEqual(self.a.get('/api/config').json['user']['id'],original);self.assertEqual(self.a.get('/api/account').json['balance'],2100)
    def test_disabled_configuration_csrf_cancel_and_safe_redirect(self):
        self.assertEqual(self.a.post('/api/auth/google/start',json={}).status_code,403)
        with patch.dict(os.environ,{'GOOGLE_CLIENT_SECRET':''}):
            self.assertFalse(self.a.get('/api/config').json['googleEnabled']);self.assertEqual(self.post(self.a,'auth/google/start').status_code,503)
        state=self.start(body={'returnTo':'https://evil.test/#profile'})
        with patch.object(requests.sessions.Session,'request') as network:
            result=self.a.get('/auth/google/callback?'+urlencode({'state':state,'error':'access_denied','error_description':'PRIVATE-DETAIL'}));network.assert_not_called()
        self.assertEqual(result.location,'/#login');self.assertIn('canceled',self.a.get('/api/config').json['oauthError'])
        self.assertEqual(google_login.return_path('//evil.test/#works'),'/#works')
        self.assertEqual(google_login.return_path('#cast/cheating-fiance'),'/#cast/cheating-fiance')
        self.assertEqual(google_login.return_path('#cast/../../admin'),'/#works')
        self.assertEqual(google_login.return_path('?checkout=success&order='+'a'*32+'#coins'),'/?checkout=success&order='+'a'*32+'#coins')
    def test_callback_access_log_redacts_query(self):
        record=logging.LogRecord('werkzeug',20,'',0,'GET /auth/google/callback?code=PRIVATE&state=SECRET HTTP/1.1',(),None)
        google_login.CallbackLogFilter().filter(record);self.assertNotIn('PRIVATE',record.getMessage());self.assertIn('[redacted]',record.getMessage())

if __name__=='__main__':unittest.main()
