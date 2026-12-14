import io
import hashlib
import json
import mimetypes
import os
from pathlib import Path
from html import unescape
import re
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile
import fcntl
import subprocess
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
import app, account, episode_bundle, generation, storage
from paths import image_directory
from tenancy import OWNER, visitor


def photo(color='blue'):
    data=io.BytesIO();Image.new('RGB',(80,100),color).save(data,format='PNG');data.seek(0);return data


class HostedTests(unittest.TestCase):
    origin='https://panel.example.test'

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.env=patch.dict(os.environ,{'PANELPLAY_MODE':'hosted','PANELPLAY_DATA_DIR':self.temp.name,
            'PANELPLAY_PUBLIC_URL':self.origin,'PANELPLAY_SESSION_SECRET':'s'*40,
            'PANELPLAY_ACCESS_PASSWORD':'visitor-pass-test','PANELPLAY_ADMIN_PASSWORD':'admin-password-test',
            'OPENAI_API_KEY':'SERVER-ONLY-KEY','PANELPLAY_WELCOME_CREDITS':'1500',
            'PANELPLAY_DAILY_PAGE_LIMIT':'30','PANELPLAY_MAX_PENDING_JOBS':'8'},clear=True)
        self.env.start()
        self.book={'id':'sb_'+'a'*24,'title':'雨停之前','createdAt':storage.now(),'style':'watercolor','language':'zh',
            'sourceDraftId':'PRIVATE-DRAFT','pages':[{'title':p,'rows':[{'height':180,'panels':[{'text':'PRIVATE-SCRIPT'}]}]} for p in ['P01','P02-A','P02-B']],
            'originals':{str(i):f'page-{i+1}.png' for i in range(3)},'routePageCount':2,
            'interaction':{'version':1,'startPageId':'P01','pageIds':['P01','P02-A','P02-B'],'nodes':{
            'P01':{'ending':False,'choices':[{'id':'A','text':'选一','targetPageId':'P02-A'},{'id':'B','text':'选二','targetPageId':'P02-B'}]},
            'P02-A':{'ending':True,'choices':[]},'P02-B':{'ending':True,'choices':[]}}}}
        root=storage.folder('storyboards',self.book['id']);root.mkdir(parents=True)
        for name in self.book['originals'].values(): (root/name).write_bytes(photo().read())
        storage.atomic_json(root/'storyboard.json',self.book)
        storage.atomic_json(Path(self.temp.name)/'player-featured.json',{'storyboardId':self.book['id']})
        self.app=app.create_app();self.a=self.app.test_client();self.b=self.app.test_client()

    def tearDown(self):self.env.stop();self.temp.cleanup()

    def request(self,client,path,method='GET',**kwargs):
        return client.open(path,method=method,base_url=self.origin,**kwargs)

    def login(self,client,admin=False):
        if not admin:
            csrf=self.request(client,'/api/config').get_json()['csrfToken']
            response=self.request(client,'/api/auth/register','POST',json={'email':f'{id(client)}@example.test','name':'You','password':'fixture-password-123'},headers={'X-CSRF-Token':csrf})
            self.assertEqual(response.status_code,201,response.get_json())
            return response.get_json()['csrfToken']
        response=self.request(client,'/admin/login')
        csrf=re.search(r'name="csrf" value="([^"]+)"',response.text).group(1)
        response=self.request(client,'/admin/login','POST',data={'csrf':csrf,'password':'admin-password-test'})
        self.assertEqual(response.status_code,302,response.text)
        with client.session_transaction(base_url=self.origin) as value:return value['csrf']

    def cast(self,client,csrf):
        response=self.request(client,'/api/episode/cast','POST',headers={'X-CSRF-Token':csrf},data={
            'route':json.dumps(['P01','P02-B']),'photoConsent':'v1'})
        self.assertEqual(response.status_code,201,response.get_json());return response.get_json()

    def draw(self, client, csrf, identity, pages, **extra):
        return self.request(client, f'/api/productions/{identity}/generate', 'POST',
            headers={'X-CSRF-Token':csrf},data={'pages':json.dumps(pages),'photoConsent':'v1',
            'selfPhoto':(photo(),'self.png'),'opponentPhoto':(photo('red'),'other.png'),**extra})

    def finished(self,client,identity):
        for _ in range(200):
            value=self.request(client,'/api/productions/'+identity).get_json()
            if value['status'] not in {'generating','queued'}:return value
            time.sleep(.01)
        self.fail('Job did not finish')

    def test_static_webp_does_not_depend_on_system_mime_database(self):
        with patch.dict(mimetypes.types_map, {'.webp':'application/octet-stream'}):
            client = app.create_app().test_client()
            covers = list((Path(self.app.static_folder)/'assets').glob('*.webp'))
            self.assertTrue(covers)
            for cover in covers:
                with self.subTest(cover=cover.name), self.request(client, '/static/assets/'+cover.name) as response:
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.mimetype, 'image/webp')
                    self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')

    def test_600_welcome_credits_are_consistent_and_leave_existing_accounts_unchanged(self):
        self.login(self.a)
        self.assertEqual(self.request(self.a,'/api/account').json['balance'],1500)
        with patch.dict(os.environ,{'PANELPLAY_WELCOME_CREDITS':'600'}):
            self.login(self.b)
            before=self.request(self.b,'/api/account').json
            self.assertEqual(before['balance'],600)
            self.assertEqual(len([row for row in before['history'] if row['id']=='welcome']),1)
            self.assertEqual(self.request(self.b,'/api/account').json['balance'],600)
            self.assertEqual(self.request(self.a,'/api/account').json['balance'],1500)
            catalog=self.request(self.b,'/api/payments/config').json
            self.assertEqual((catalog['welcomeCredits'],catalog['pagePrice']),(600,300))
            admin=self.app.test_client();self.login(admin,True)
            self.assertIn('600 welcome credits',self.request(admin,'/admin').text)

    def test_auth_origin_csrf_host_and_local_mode_guards(self):
        with self.request(self.a,'/') as response:self.assertEqual(response.status_code,200)
        self.assertEqual(self.request(self.a,'/api/productions').status_code,401)
        self.assertEqual(self.request(self.a,'/api/health').status_code,200)
        self.assertEqual(self.a.get('/api/health',base_url='https://evil.example').status_code,403)
        self.assertEqual(self.a.get('/api/health',base_url='https://healthcheck.railway.app').status_code,200)
        self.assertEqual(self.a.head('/api/health',base_url='https://healthcheck.railway.app').status_code,200)
        for path in ['/api/config', '/api/productions', '/admin']:
            self.assertEqual(self.a.get(path,base_url='https://healthcheck.railway.app').status_code,403)
        csrf=self.login(self.a)
        self.assertEqual(self.request(self.a,'/api/account','PATCH',json={'name':'new'}).status_code,403)
        self.assertEqual(self.request(self.a,'/api/account','PATCH',json={'name':'new'},headers={'X-CSRF-Token':csrf,'Origin':'https://evil.example'}).status_code,403)
        self.assertEqual(self.request(self.a,'/api/account','PATCH',json={'name':'new'},headers={'X-CSRF-Token':csrf}).status_code,200)
        with patch.dict(os.environ,{'PANELPLAY_MODE':'local'}):
            local=app.create_app().test_client()
            self.assertEqual(local.get('/api/health',environ_overrides={'REMOTE_ADDR':'203.0.113.1'}).status_code,403)

    def test_private_files_manifests_downloads_and_wallet_are_isolated(self):
        ca=self.login(self.a);cb=self.login(self.b);work=self.cast(self.a,ca)
        self.assertEqual(self.request(self.b,'/api/productions').get_json()['items'],[])
        paths=['/api/productions/'+work['id'],f"/api/productions/{work['id']}/files/female.png",
               '/api/productions/'+work['id']+'/download?scope=all']
        for path in paths:self.assertEqual(self.request(self.b,path).status_code,404,path)
        self.assertEqual(self.request(self.b,'/api/productions/'+work['id'],'DELETE',headers={'X-CSRF-Token':cb}).status_code,404)
        rename='/api/productions/'+work['id']+'/characters'
        names={'maleName':'Noah','femaleName':'Alice'}
        self.assertEqual(self.request(self.b,rename,'PATCH',headers={'X-CSRF-Token':cb},json=names).status_code,404)
        self.assertEqual(self.request(self.a,rename,'PATCH',json=names).status_code,403)
        changed=self.request(self.a,rename,'PATCH',headers={'X-CSRF-Token':ca},json=names)
        self.assertEqual(changed.status_code,200,changed.get_json())
        self.assertEqual(changed.get_json()['characters']['female']['name'],'Alice')
        with self.request(self.a,f"/api/productions/{work['id']}/files/female.png") as result:
            self.assertEqual(result.status_code,404);self.assertEqual(result.headers['Cache-Control'],'no-store')
        self.assertEqual(self.request(self.a,'/api/account/claim','POST',json={'pack':'premium','requestId':'free'},headers={'X-CSRF-Token':ca}).status_code,400)
        for path in ['/api/scenarios','/api/revenge','/api/storyboards']:
            self.assertEqual(self.request(self.a,path).status_code,404)
        self.assertFalse((Path(self.temp.name)/'productions').exists())
        self.assertIsNone(OWNER.get())

    def test_new_hosted_cast_pins_template_without_copying_originals_or_script(self):
        ca=self.login(self.a);cb=self.login(self.b)
        work=self.cast(self.a,ca)
        owner=self.request(self.a,'/api/account').get_json()['spaceId']
        path=Path(self.temp.name)/'visitors'/owner/'productions'/work['id']
        self.assertEqual(sorted(p.name for p in path.iterdir()),['manifest.json'])
        raw=json.loads((path/'manifest.json').read_text())
        self.assertEqual(raw['templateId'],self.book['id'])
        self.assertNotIn('source',raw)
        self.assertNotIn('originals',raw)
        self.assertNotIn('templateId',work)
        self.assertEqual(work['originalUrls'],{})
        self.assertNotIn('PRIVATE-SCRIPT',json.dumps(work))
        self.assertEqual(self.request(self.a,f"/api/productions/{work['id']}/files/original-1.png").status_code,404)
        self.assertEqual(self.request(self.b,f"/api/productions/{work['id']}").status_code,404)
        self.assertEqual(self.request(self.b,f"/api/productions/{work['id']}/files/male.png").status_code,404)
        # Publishing another version must not switch a previously created comic.
        alternate={**self.book,'id':'sb_'+'b'*24,'pages':[dict(page,title='NEW VERSION') for page in self.book['pages']]}
        storage.atomic_json(storage.folder('storyboards',alternate['id'])/'storyboard.json',alternate)
        storage.atomic_json(Path(self.temp.name)/'player-featured.json',{'storyboardId':alternate['id']})
        saved=self.request(self.a,f"/api/productions/{work['id']}").get_json()
        self.assertEqual(saved['source']['pages'][0]['title'],'P01')
        update=self.request(self.a,f"/api/productions/{work['id']}/reading",'PUT',
                            headers={'X-CSRF-Token':ca},json={'route':['P01']})
        self.assertEqual(update.status_code,200,update.get_json())
        raw=json.loads((path/'manifest.json').read_text())
        self.assertEqual(raw['templateId'],self.book['id'])
        self.assertNotIn('source',raw)

    def test_legacy_hosted_comic_keeps_its_own_template_and_originals(self):
        from werkzeug.datastructures import FileStorage
        ca=self.login(self.a)
        owner=self.request(self.a,'/api/account').get_json()['spaceId']
        with visitor(owner):
            legacy=storage.create_production(self.book['id'],'Old comic','Evan','Maya',
                       FileStorage(stream=photo('red'),filename='male.png'),FileStorage(stream=photo(),filename='female.png'))
        old=self.request(self.a,f"/api/productions/{legacy['id']}").get_json()
        self.assertNotIn('templateId',old)
        self.assertEqual(len(old['originalUrls']),3)
        with self.request(self.a,old['originalUrls']['0']) as response:
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.data,photo().read())
        updated=self.request(self.a,f"/api/productions/{legacy['id']}/reading",'PUT',
                             headers={'X-CSRF-Token':ca},json={'route':['P01']})
        self.assertEqual(updated.status_code,200,updated.get_json())
        persisted=json.loads((Path(self.temp.name)/'visitors'/owner/'productions'/legacy['id']/'manifest.json').read_text())
        self.assertIn('source',persisted)
        self.assertNotIn('templateId',persisted)

    def test_recovery_key_restores_the_same_workspace_without_another_welcome_grant(self):
        ca=self.login(self.a);cb=self.login(self.b);work=self.cast(self.a,ca)
        first=self.request(self.a,'/api/account').get_json();identity=first['spaceId']
        result=self.request(self.a,'/api/account/recovery-key','POST',headers={'X-CSRF-Token':ca})
        self.assertEqual(result.status_code,200,result.get_json());key=result.get_json()['recoveryKey']
        raw=(Path(self.temp.name)/'visitors'/identity/'player-account.json').read_text()
        self.assertNotIn(key,raw);self.assertTrue(self.request(self.a,'/api/account').get_json()['hasRecoveryKey'])
        self.assertEqual(self.request(self.b,'/api/account/restore','POST',json={'recoveryKey':key}).status_code,403)
        restored=self.request(self.b,'/api/account/restore','POST',headers={'X-CSRF-Token':cb},json={'recoveryKey':key})
        self.assertEqual(restored.status_code,200,restored.get_json())
        second=self.request(self.b,'/api/account').get_json()
        self.assertEqual(second['spaceId'],identity);self.assertEqual(second['balance'],first['balance'])
        self.assertEqual(len(second['history']),len(first['history']))
        self.assertEqual(self.request(self.b,'/api/productions').get_json()['items'][0]['id'],work['id'])
        replacement=self.request(self.a,'/api/account/recovery-key','POST',headers={'X-CSRF-Token':ca}).get_json()['recoveryKey']
        cb=self.request(self.b,'/api/config').get_json()['csrfToken']
        self.assertEqual(self.request(self.b,'/api/account/restore','POST',headers={'X-CSRF-Token':cb},json={'recoveryKey':key}).status_code,400)
        self.assertNotEqual(key,replacement)

    def test_stripe_webhook_without_a_cookie_only_credits_the_order_owner(self):
        import hashlib,hmac,copy
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        import payments
        from test_payments import PaymentTests
        config={'PANELPLAY_STRIPE_MODE':'test','STRIPE_SECRET_KEY':'sk_test_fixture_not_real','STRIPE_WEBHOOK_SECRET':'whsec_fixture_not_real'}
        api=MagicMock();fixture=SimpleNamespace(sessions={})
        api.v1.checkout.sessions.create.side_effect=lambda params,options:PaymentTests.create_session(fixture,params,options)
        api.v1.checkout.sessions.retrieve.side_effect=lambda identity,*args:copy.deepcopy(fixture.sessions[identity])
        with patch.dict(os.environ,config),patch.object(payments,'client',return_value=api):
            ca=self.login(self.a);cb=self.login(self.b)
            purchase={'pack':'starter','requestId':'hosted-checkout-fixture-0001'}
            self.assertEqual(self.request(self.a,'/api/payments/checkout','POST',headers={'X-CSRF-Token':ca},json=purchase).status_code,200)
            self.request(self.a,'/api/account/recovery-key','POST',headers={'X-CSRF-Token':ca})
            response=self.request(self.a,'/api/payments/checkout','POST',headers={'X-CSRF-Token':ca},json=purchase)
            self.assertEqual(response.status_code,200,response.get_json());identity=response.get_json()['orderId']
            self.assertEqual(self.request(self.b,'/api/payments/orders/'+identity).status_code,404)
            self.assertEqual(self.request(self.b,'/api/payments/orders/'+identity+'/sync','POST',headers={'X-CSRF-Token':cb}).status_code,404)
            session=fixture.sessions['cs_test_'+identity];session.update(status='complete',payment_status='paid')
            raw=json.dumps({'id':'evt_hosted_fixture','object':'event','type':'checkout.session.completed','livemode':False,'data':{'object':session}}).encode()
            timestamp=str(int(time.time()));digest=hmac.new(config['STRIPE_WEBHOOK_SECRET'].encode(),timestamp.encode()+b'.'+raw,hashlib.sha256).hexdigest()
            outsider=self.app.test_client()
            self.assertEqual(self.request(outsider,'/api/payments/webhook','POST',data=raw,content_type='application/json').status_code,400)
            for _ in range(2):
                result=self.request(outsider,'/api/payments/webhook','POST',data=raw,content_type='application/json',headers={'Stripe-Signature':f't={timestamp},v1={digest}'})
                self.assertEqual(result.status_code,200,result.get_json())
            self.assertEqual(self.request(self.a,'/api/account').get_json()['balance'],4500)
            self.assertEqual(self.request(self.b,'/api/account').get_json()['balance'],1500)
            self.assertIsNone(OWNER.get())

    def test_worker_uses_server_credentials_and_keeps_owner_context_and_refunds_failure(self):
        csrf=self.login(self.a);self.login(self.b);work=self.cast(self.a,csrf)
        owner=self.request(self.a,'/api/account').get_json()['spaceId']
        calls=[]
        def render(manifest,index,settings):
            self.assertEqual(OWNER.get(),owner);calls.append(dict(settings))
            if index==1:raise RuntimeError('private upstream detail')
            directory=image_directory();directory.mkdir(exist_ok=True)
            (directory/'test.png').write_bytes(photo().read());return '/static/images/test.png'
        with patch.object(generation,'render_page',side_effect=render):
            response=self.draw(self.a,csrf,work['id'],[0,1],provider='codex',apiKey='ATTACKER',baseUrl='http://127.0.0.1',model='attacker')
            self.assertEqual(response.status_code,202,response.get_json());result=self.finished(self.a,work['id'])
        self.assertEqual(result['job']['completed'],1);self.assertEqual(result['status'],'failed')
        directory=Path(self.temp.name)/'visitors'/owner/'productions'/work['id']
        stored=json.loads((directory/'manifest.json').read_text())
        self.assertNotIn('source',stored);self.assertNotIn('originals',stored)
        self.assertEqual(stored['templateId'],self.book['id'])
        self.assertEqual(len(list(directory.glob('page-*.png'))),1)
        self.assertEqual(list(directory.glob('original-*.png')),[])
        self.assertEqual(sorted(p.name for p in directory.iterdir()),['manifest.json',next(directory.glob('page-*.png')).name])
        self.assertNotIn('_character_photos',json.dumps(stored))
        self.assertEqual(stored['job']['photoConsentVersion'],'v1')

        self.assertTrue(all(c['apiKey']=='SERVER-ONLY-KEY' and c['provider']=='openai' and c['baseUrl']=='https://api.openai.com/v1' and c['model']!='attacker' for c in calls))
        self.assertEqual(self.request(self.a,'/api/account').get_json()['balance'],1200)
        self.assertEqual(self.request(self.b,'/api/account').get_json()['balance'],1500)
        payload=json.dumps(result)+json.dumps(self.request(self.a,'/api/config').get_json())
        self.assertNotIn('SERVER-ONLY-KEY',payload);self.assertNotIn('private upstream detail',payload)
        with self.request(self.a,'/api/productions/'+work['id']+'/download?scope=all') as response:
            with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
                self.assertEqual(set(archive.namelist()),{'storyboard.json','page-01.png'})
                self.assertNotIn('PRIVATE-SCRIPT',archive.read('storyboard.json').decode())

    def test_recovery_refunds_each_visitor_and_clears_pending_queue(self):
        for client in [self.a,self.b]:
            csrf=self.login(client);work=self.cast(client,csrf)
            with patch.object(generation.EXECUTOR,'submit'):
                response=self.draw(client,csrf,work['id'],[0])
            self.assertEqual(response.status_code,202,response.get_json())
            self.assertEqual(self.request(client,'/api/account').get_json()['balance'],1200)
        generation.recover_jobs()
        for client in [self.a,self.b]:
            self.assertEqual(self.request(client,'/api/account').get_json()['balance'],1500)
            self.assertEqual(self.request(client,'/api/productions').get_json()['items'][0]['status'],'interrupted')
        self.assertEqual(json.loads((Path(self.temp.name)/'generation-limits.json').read_text())['pending'],[])
        generation.recover_jobs()
        self.assertEqual(self.request(self.a,'/api/account').get_json()['balance'],1500)

    def save_portrait(self, client, csrf, color='red', **override):
        portrait=io.BytesIO()
        exif=Image.Exif();exif[270]='original-private-metadata'
        Image.new('RGB',(80,100),color).save(portrait,format='JPEG',exif=exif)
        portrait.seek(0)
        return self.request(client,'/api/photos','POST',headers={'X-CSRF-Token':csrf},data={
            'storageConsent':'private-photo-library-v1','photoConsent':'v1',
            'photo':(portrait,'private-filename.jpg'),**override})

    def test_opt_in_photo_library_is_private_compressed_and_deletable(self):
        self.assertEqual(self.request(self.a,'/api/photos').status_code,401)
        csrf=self.login(self.a);other=self.login(self.b)
        root=Path(self.temp.name)/'saved-portraits'
        self.assertEqual(self.save_portrait(self.a,csrf,storageConsent='').status_code,400)
        self.assertEqual(self.save_portrait(self.a,csrf,photoConsent='').status_code,400)
        self.assertEqual(self.save_portrait(self.a,'wrong').status_code,403)
        self.assertEqual(self.save_portrait(self.a,csrf,photo=(io.BytesIO(b'bad'),'bad.jpg')).status_code,400)
        self.assertFalse(root.exists())
        response=self.save_portrait(self.a,csrf)
        self.assertEqual(response.status_code,201,response.json)
        saved=response.json['photo'];identity=saved['id']
        self.assertEqual(set(saved),{'id','savedAt'})
        self.assertEqual(self.save_portrait(self.a,csrf).json['photo'],saved)
        self.assertEqual(self.request(self.a,'/api/photos').json['items'],[saved])
        url=f'/api/photos/{identity}/image'
        result=self.request(self.a,url)
        self.assertEqual((result.status_code,result.content_type),(200,'image/jpeg'))
        self.assertEqual(result.headers['Cache-Control'],'no-store')
        self.assertEqual(result.headers['Cross-Origin-Resource-Policy'],'same-origin')
        self.assertNotIn(b'original-private-metadata',result.data)
        files=list(root.glob('*/*.jpg'));self.assertEqual(len(files),1)
        self.assertEqual(files[0].stat().st_mode & 0o777,0o600)
        self.assertEqual(self.request(self.b,'/api/photos').json['items'],[])
        self.assertEqual(self.request(self.b,url).status_code,404)
        self.assertEqual(self.request(self.b,'/api/photos/'+identity,'DELETE',headers={'X-CSRF-Token':other}).status_code,404)
        self.assertEqual(self.request(self.a,'/api/photos/'+identity,'DELETE').status_code,403)
        self.assertEqual(self.request(self.a,'/api/photos/'+identity,'DELETE',headers={'X-CSRF-Token':csrf}).status_code,200)
        self.assertFalse(files[0].exists())
        self.assertEqual(self.request(self.a,url).status_code,404)
        self.assertEqual(self.request(self.a,'/api/photos').json['items'],[])

    def test_reuse_and_mixed_portraits_keep_role_order_and_reject_other_accounts_or_removed(self):
        csrf=self.login(self.a);other=self.login(self.b)
        work=self.cast(self.a,csrf);other_work=self.cast(self.b,other)
        key=self.save_portrait(self.a,csrf,'red').json['photo']['id']
        blue=self.save_portrait(self.a,csrf,'blue').json['photo']['id']
        def generate(client,token,identity,**data):
            return self.request(client,f'/api/productions/{identity}/generate','POST',
                headers={'X-CSRF-Token':token},content_type='multipart/form-data',data={'pages':'[0]','photoConsent':'v1',**data})
        with patch.object(generation.EXECUTOR,'submit') as submit:
            unauthorized=generate(self.b,other,other_work['id'],selfPhotoId=key,opponentPhoto=(photo(),'once.png'))
            self.assertEqual(unauthorized.status_code,404)
            self.assertEqual(self.request(self.b,'/api/account').json['balance'],1500)
            rejected=generate(self.a,csrf,work['id'],selfPhotoId=key,selfPhoto=(photo(),'once.png'),opponentPhotoId=blue)
            self.assertEqual(rejected.status_code,400)
            self.assertEqual(self.request(self.a,'/api/account').json['balance'],1500)
            submit.assert_not_called()
            own=generate(self.a,csrf,work['id'],selfPhotoId=key,opponentPhoto=(photo('blue'),'once.png'))
            self.assertEqual(own.status_code,202,own.json)
            args=submit.call_args.args
            first,second=args[-1]['_character_photos']
            self.assertEqual(Image.open(io.BytesIO(first)).getpixel((0,0)),(0,0,255))
            red=Image.open(io.BytesIO(second)).getpixel((0,0))
            self.assertGreater(red[0],245)
            self.assertEqual(own.json['savedPhotos'],{'selfPhoto':key})
            self.assertEqual(len(list((Path(self.temp.name)/'saved-portraits').glob('*/*.jpg'))),2)
        generation.recover_jobs()
        self.request(self.a,'/api/photos/'+key,'DELETE',headers={'X-CSRF-Token':csrf})
        self.assertEqual(generate(self.a,csrf,work['id'],selfPhotoId=key,opponentPhotoId=blue).status_code,404)
        self.assertEqual(self.request(self.a,'/api/account').json['balance'],1500)

    def test_wrong_or_missing_photo_consent_and_bad_photo_stop_before_generation(self):
        csrf=self.login(self.a);work=self.cast(self.a,csrf)
        self.assertEqual(self.request(self.a,'/api/episode/cast','POST',
            headers={'X-CSRF-Token':csrf},data={'route':'["P01","P02-B"]'}).status_code,400)
        with patch.object(generation.provider,'OpenAI') as client, patch.object(generation.EXECUTOR,'submit') as start:
            response=self.draw(self.a,csrf,work['id'],[0],photoConsent='')
            self.assertEqual(response.status_code,400)
            response=self.draw(self.a,csrf,work['id'],[0],selfPhoto=(io.BytesIO(b'bad bytes'),'broken.png'))
            self.assertEqual(response.status_code,400,response.get_json())
            client.assert_not_called()
            start.assert_not_called()
        self.assertEqual(self.request(self.a,'/api/account').get_json()['balance'],1500)

    def test_hosted_generation_upload_stream_is_memory_only_and_cleared_after_work(self):
        csrf=self.login(self.a);work=self.cast(self.a,csrf)
        data=io.BytesIO();Image.frombytes('RGB',(540,540),os.urandom(540*540*3)).save(data,format='PNG');data.seek(0)
        self.assertGreater(len(data.getvalue()),512*1024)
        seen=[]
        def render(manifest,index,settings):
            photo_files=settings['_character_photos']
            self.assertEqual(len(photo_files),2)
            self.assertTrue(all(isinstance(raw,bytes) and raw.startswith(b'\x89PNG') for raw in photo_files))
            seen.append(settings)
            raise RuntimeError('fixture provider failure')
        original=storage.normalize_photo
        def check_stream(upload,destination):
            self.assertIsInstance(upload.stream, io.BytesIO)
            return original(upload,destination)
        with patch.object(storage,'normalize_photo',side_effect=check_stream),patch.object(generation,'render_page',side_effect=render):
            result=self.draw(self.a,csrf,work['id'],[0],selfPhoto=(data,'memory-only.png'))
            self.assertEqual(result.status_code,202,result.get_json())
            self.assertEqual(self.finished(self.a,work['id'])['status'],'failed')
        for _ in range(40):
            if seen and '_character_photos' not in seen[0]:break
            time.sleep(.01)
        self.assertTrue(seen)
        self.assertNotIn('_character_photos',seen[0])

    def test_openai_receives_in_memory_portraits_and_layout_but_no_persistent_originals(self):
        import base64
        from types import SimpleNamespace
        csrf=self.login(self.a);work=self.cast(self.a,csrf)
        owner=self.request(self.a,'/api/account').get_json()['spaceId']
        with patch.object(generation.provider,'OpenAI') as sdk:
            result=base64.b64encode(photo('green').read()).decode()
            sdk.return_value.images.edit.return_value=SimpleNamespace(data=[SimpleNamespace(b64_json=result)])
            self.assertEqual(self.draw(self.a,csrf,work['id'],[0]).status_code,202)
            finished=self.finished(self.a,work['id'])
            self.assertEqual(finished['job']['status'],'completed',finished['job'])
            references=sdk.return_value.images.edit.call_args.kwargs['image']
            self.assertEqual(len(references),3)
            self.assertTrue(all(isinstance(ref,io.BytesIO) for ref in references))
            self.assertEqual(Image.open(references[0]).getpixel((0,0)),(255,0,0))
            self.assertEqual(Image.open(references[1]).getpixel((0,0)),(0,0,255))
        with visitor(owner):
            directory=storage.folder('productions',work['id'])
            self.assertEqual(len(list(directory.glob('*.png'))),1)
            self.assertEqual(len(list(directory.glob('.*.png'))),0)

    def test_daily_limit_rejection_does_not_take_visitor_credits(self):
        with patch.dict(os.environ,{'PANELPLAY_DAILY_PAGE_LIMIT':'1'}):
            ca=self.login(self.a);cb=self.login(self.b)
            wa=self.cast(self.a,ca);wb=self.cast(self.b,cb)
            with patch.object(generation.EXECUTOR,'submit'):
                self.assertEqual(self.draw(self.a,ca,wa['id'],[0]).status_code,202)
                result=self.draw(self.b,cb,wb['id'],[0])
            self.assertEqual(result.status_code,400,result.get_json())
            self.assertEqual(self.request(self.b,'/api/account').get_json()['balance'],1500)
            self.assertEqual(self.request(self.b,'/api/productions/'+wb['id']).get_json()['status'],'ready')

    def test_admin_catalog_tracks_each_import_without_replacing_the_featured_story(self):
        from story_details import STORIES
        admin = self.app.test_client()
        csrf = self.login(admin, True)
        page = self.request(admin, '/admin').text
        self.assertIn('0 of 15 published', page)
        self.assertIn('Missing (15)', page)
        self.assertEqual(self.request(admin, '/admin/import', 'POST').status_code, 403)
        for number, (slug, story) in enumerate(STORIES.items(), 1):
            bundle = io.BytesIO()
            episode_bundle.export_bundle(dict(self.book, title=story['title']), bundle)
            bundle.seek(0)
            response = self.request(admin, '/admin/import', 'POST',
                                    data={'csrf': csrf, 'bundle': (bundle, 'story.zip')})
            self.assertEqual(response.status_code, 302)
            page = self.request(admin, '/admin').text
            self.assertIn(f"Imported: {story['title']} · 3 pages", unescape(page))
            self.assertIn(f'{number} of 15 published', page)
            self.assertIn(f'href="/#episode/{slug}"', page)
            self.assertNotIn('PRIVATE-SCRIPT', page)
            if number < 15:
                self.assertIn(f'Missing ({15-number})', page)
        self.assertIn('All stories are published.', page)
        self.assertNotIn('Missing (', page)
        self.assertNotIn('Imported:', self.request(admin, '/admin').text)
        self.assertEqual(len(self.request(self.a, '/api/catalog').get_json()['items']), 15)
        self.assertEqual(self.request(self.a, '/api/episode').get_json()['id'], 'cheap-ex')

    def test_admin_upload_size_error_is_not_a_photo_error(self):
        admin = self.app.test_client()
        csrf = self.login(admin, True)
        self.app.config['MAX_CONTENT_LENGTH'] = 100
        response = self.request(admin, '/admin/import', 'POST',
                                data={'csrf': csrf, 'bundle': (io.BytesIO(b'x'*200), 'story.zip')})
        self.assertEqual(response.status_code, 413)
        self.assertIn('100 MB', response.get_json()['error'])
        self.assertNotIn('photo', response.get_json()['error'])

    def test_admin_chunk_retry_integrity_and_session_isolation(self):
        from bundle_upload import CHUNK
        csrf = self.login(self.a, True)
        other = self.login(self.b, True)
        # Random pixels keep the fixture ZIP larger than two full chunks.
        root = storage.folder('storyboards', self.book['id'])
        Image.frombytes('RGB', (900, 900), os.urandom(900*900*3)).save(root/'page-1.png')
        bundle = io.BytesIO()
        title = 'My Cheap Ex Is About to Pay'
        episode_bundle.export_bundle(dict(self.book, title=title), bundle)
        raw = bundle.getvalue()
        self.assertTrue(2 * CHUNK < len(raw) < 3 * CHUNK)
        digest = hashlib.sha256(raw).hexdigest()

        def send(offset, client=self.a, token=csrf, data=None, sha=digest, size=len(raw)):
            return self.request(client, '/admin/import/chunk', 'POST',
                                headers={'X-CSRF-Token': token, 'X-Upload-SHA256': sha,
                                         'X-Upload-Offset': str(offset), 'X-Upload-Size': str(size)},
                                content_type='application/octet-stream',
                                data=raw[offset:offset+CHUNK] if data is None else data)

        self.assertEqual(send(0, self.app.test_client()).status_code, 302)
        self.assertEqual(send(0, token='bad').status_code, 403)
        self.assertEqual(send(0, size=episode_bundle.MAX_ARCHIVE + 1).status_code, 400)
        self.assertEqual(send(0, data=b'x'*(CHUNK+1)).status_code, 413)
        self.assertEqual(send(0, data=b'short').status_code, 400)
        self.assertEqual(send(1).status_code, 400)
        self.assertEqual(send(CHUNK).get_json()['nextOffset'], 0)
        self.assertEqual(send(0).get_json(), {'complete':False, 'nextOffset':CHUNK})
        self.assertEqual(send(0, self.b, other).status_code, 409)
        self.assertEqual(send(CHUNK, self.b, other).status_code, 409)
        self.assertEqual(send(0, data=b'x'*CHUNK).status_code, 409)
        self.assertEqual(send(0).get_json()['nextOffset'], CHUNK)
        self.assertEqual(send(2*CHUNK).get_json()['nextOffset'], CHUNK)
        self.assertEqual(send(CHUNK).get_json()['nextOffset'], 2*CHUNK)
        self.assertEqual(self.request(self.a, '/api/catalog').get_json()['items'], [])
        with patch.object(episode_bundle, 'import_bundle', wraps=episode_bundle.import_bundle) as importer:
            result = send(2*CHUNK)
            self.assertEqual(result.get_json(), {'complete':True, 'nextOffset':len(raw),
                                                  'title':title, 'pageCount':3})
            self.assertEqual(send(2*CHUNK).get_json(), result.get_json())
            self.assertEqual(send(0, data=b'z'*CHUNK).status_code, 409)
            importer.assert_called_once()
        self.assertEqual(self.request(self.a, '/api/catalog').get_json()['items'][0]['id'], 'cheap-ex')

    def test_admin_chunk_failure_and_stale_upload_release_slot(self):
        from bundle_upload import CHUNK, IDLE_SECONDS
        csrf = self.login(self.a, True)
        other = self.login(self.b, True)

        def send(client, token, size, data, digest='0'*64):
            return self.request(client, '/admin/import/chunk', 'POST',
                                headers={'X-CSRF-Token':token, 'X-Upload-SHA256':digest,
                                         'X-Upload-Size':str(size), 'X-Upload-Offset':'0'},
                                content_type='application/octet-stream', data=data)

        self.assertEqual(send(self.a, csrf, CHUNK+1, b'x'*CHUNK).status_code, 200)
        self.assertEqual(send(self.b, other, 1, b'y').status_code, 409)
        with patch('bundle_upload.time.monotonic', return_value=time.monotonic()+IDLE_SECONDS+1):
            result = send(self.b, other, 1, b'y')
            self.assertEqual(result.status_code, 400)
            self.assertIn('digest mismatch', result.get_json()['error'])
        self.assertEqual(send(self.a, csrf, 1, b'x', hashlib.sha256(b'x').hexdigest()).status_code, 400)
        self.assertEqual(send(self.b, other, 1, b'y').status_code, 400)

    def test_admin_private_import_and_idempotent_credit_grant(self):
        ca=self.login(self.a);self.request(self.a,'/api/account')
        owner=self.request(self.a,'/api/account').get_json()['spaceId']
        self.assertEqual(self.request(self.a,'/admin').status_code,302)
        admin=self.app.test_client();csrf=self.login(admin,True)
        bundle=io.BytesIO();episode_bundle.export_bundle(self.book,bundle);bundle.seek(0)
        with zipfile.ZipFile(bundle) as archive:
            self.assertNotIn('PRIVATE-DRAFT',archive.read('storyboard.json').decode())
        bundle.seek(0)
        response=self.request(admin,'/admin/import','POST',data={'csrf':csrf,'bundle':(bundle,'episode.zip')})
        self.assertEqual(response.status_code,302,response.get_json())
        page = self.request(admin, '/admin').text
        self.assertIn('Imported: Before the Rain Stops · 3 pages', page)
        self.assertIn('Not listed on the home page', page)
        self.assertIn('0 of 15 published', page)
        imported=json.loads((Path(self.temp.name)/'player-featured.json').read_text())['storyboardId']
        self.assertNotEqual(imported,self.book['id'])
        self.assertEqual(self.request(self.a,'/api/episode').get_json()['title'],'Before the Rain Stops')
        for _ in range(2):
            result=self.request(admin,'/admin/credits','POST',data={'csrf':csrf,'visitor':owner,'amount':'300','requestId':'same'})
            self.assertEqual(result.status_code,302)
        self.assertEqual(self.request(self.a,'/api/account').get_json()['balance'],1800)
        malicious=io.BytesIO()
        with zipfile.ZipFile(malicious,'w') as archive:
            archive.writestr('storyboard.json',json.dumps(self.book));archive.writestr('../outside','bad')
        malicious.seek(0)
        with self.assertRaises(ValueError):episode_bundle.import_bundle(malicious)
        self.assertFalse((Path(self.temp.name).parent/'outside').exists())

    def test_hosted_fails_closed_without_required_configuration(self):
        for key in ['OPENAI_API_KEY','PANELPLAY_SESSION_SECRET','PANELPLAY_ADMIN_PASSWORD']:
            with self.subTest(key=key),patch.dict(os.environ,{key:''}):
                with self.assertRaises(ValueError):app.create_app()
        with patch.dict(os.environ,{'RAILWAY_ENVIRONMENT_ID':'test'}):
            with self.assertRaises(ValueError):app.create_app()

    def test_runtime_rejects_a_second_worker_on_the_same_volume(self):
        with (Path(self.temp.name)/'.player-worker.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            result=subprocess.run([sys.executable,'-c','import wsgi'],cwd=Path(__file__).resolve().parents[1]/'backend',
                                  env=os.environ.copy(),capture_output=True,text=True,timeout=20)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('already has a Player worker',result.stderr)


if __name__=='__main__':unittest.main()
