import io,json,os,sys,tempfile,time,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from auth_helpers import signed_client
import app,storage,generation,scenarios,account
from branching import validate_interaction,validate_guide
from paths import image_directory

def photo():
    data=io.BytesIO();Image.new('RGB',(80,100),'navy').save(data,format='PNG');data.seek(0);return data

class RevengeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.env=patch.dict(os.environ,{'PANELPLAY_DATA_DIR':self.temp.name,'PANELPLAY_STRIPE_MODE':'disabled'});self.env.start();self.client=signed_client(app.create_app())
    def tearDown(self):self.env.stop();self.temp.cleanup()
    def create(self):
        response=self.client.post('/api/revenge',data={'scenario':'boss','selfName':'主角小林','opponentName':'经理阿周','premise':'我要拿回方案署名。','selfPhoto':(photo(),'self.png'),'opponentPhoto':(photo(),'other.png')})
        self.assertEqual(response.status_code,201,response.get_json());return response.get_json()
    def wait(self,identity):
        for _ in range(300):
            work=self.client.get('/api/productions/'+identity).get_json()
            if work['status'] not in {'queued','generating','writing'}:return work
            time.sleep(.01)
        self.fail('Background job did not finish')
    def fake(self,work,index,settings):
        directory=image_directory();directory.mkdir(exist_ok=True);filename=f'qa-{time.time_ns()}.png';Image.new('RGB',(64,96),'blue').save(directory/filename);return '/backend/static/images/'+filename
    def seed(self,work):
        for index in range(9):
            name=f'page-{index+1}.png';Image.new('RGB',(64,96),(index*20,0,0)).save(storage.folder('productions',work['id'])/name);work['pages'][str(index)]={'current':0,'versions':[{'file':name}]}
        generation.save(work)
    def test_personalized_scenarios_and_gender_independent_casting(self):
        self.assertEqual(len(self.client.get('/api/scenarios').get_json()['items']),3)
        for item in scenarios.CATALOG:
            source=scenarios.build(item['id']);validate_interaction(source['interaction'],source['pages']);validate_guide(source['guide'])
            self.assertEqual([p['pageSlot'] for p in source['pages']],[1,2,2,3,3,4,4,5,5])
        work=self.create();self.assertEqual(work['source']['routePageCount'],5);self.assertIn('我要拿回方案署名',json.dumps(storage.load('productions',work['id'])['source'],ensure_ascii=False))
        prompt=generation.build_prompt(storage.load('productions',work['id']),0);self.assertIn('SELF / protagonist: 主角小林',prompt);self.assertIn('OPPONENT: 经理阿周',prompt);self.assertNotIn('MALE lead',prompt)
        self.assertFalse((Path(self.temp.name)/'storyboards').exists())
    def test_zip_exports_five_selected_pages_or_all_nine_branches(self):
        work=self.create();self.seed(work);identity=work['id'];route=['P01','P02-B','P03-A','P04-B','P05-A']
        response=self.client.put(f'/api/productions/{identity}/reading',json={'route':route});self.assertEqual(response.status_code,200);self.assertEqual(storage.load('productions',identity)['reading']['route'],route)
        response=self.client.get(f'/api/productions/{identity}/download?scope=route');self.assertEqual(response.status_code,200)
        with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
            self.assertEqual(len([n for n in archive.namelist() if n.endswith('.png')]),5)
            exported=json.loads(archive.read('storyboard.json'));self.assertEqual(exported['exportedRoute'],route);self.assertEqual(len(exported['pages']),5);self.assertNotIn('interaction',exported)
            self.assertEqual(archive.read('page-02.png'),(storage.folder('productions',identity)/'page-3.png').read_bytes());self.assertNotIn('male.png',archive.namelist());self.assertNotIn('female.png',archive.namelist())
        with zipfile.ZipFile(io.BytesIO(self.client.get(f'/api/productions/{identity}/download?scope=all').data)) as archive:self.assertEqual(len([n for n in archive.namelist() if n.endswith('.png')]),9)
        self.assertEqual(self.client.put(f'/api/productions/{identity}/reading',json={'route':['P01','P05-A']}).status_code,400)
        work=storage.load('productions',identity);work['pages'].pop('2');generation.save(work)
        self.assertEqual(self.client.get(f'/api/productions/{identity}/download?scope=route').status_code,400)
    def test_wallet_idempotency_profile_and_refund_after_failed_generation(self):
        self.assertEqual(account.public()['balance'],1500)
        for _ in range(2):self.client.post('/api/account/claim',json={'pack':'starter','requestId':'same-click'})
        self.assertEqual(account.public()['balance'],4500)
        self.assertEqual(self.client.patch('/api/account',json={'name':'小林'}).get_json()['name'],'小林')
        self.assertEqual(self.client.patch('/api/account',json={'name':' '}).status_code,400)
        work=self.create();identity=work['id']
        def fail(m,i,s):
            if i==1:raise ValueError('test failure')
            return self.fake(m,i,s)
        body={'provider':'openai','apiKey':'test-secret','pages':[0,1]}
        with patch.object(generation,'render_page',side_effect=fail):
            self.assertEqual(self.client.post(f'/api/productions/{identity}/generate',json=body).status_code,202);self.wait(identity)
        self.assertEqual(account.public()['balance'],4200);self.assertFalse(account.get()['reservations'])
        with patch.object(generation,'render_page',side_effect=self.fake) as render:
            self.client.post(f'/api/productions/{identity}/generate',json={**body,'pages':[1]});self.wait(identity);self.assertEqual([c.args[1] for c in render.call_args_list],[1])
        self.assertEqual(account.public()['balance'],3900);self.assertNotIn('test-secret',(storage.folder('productions',identity)/'manifest.json').read_text())
    def test_network_connect_timeout_is_identified_and_refunded_without_private_details(self):
        import requests
        work=self.create();identity=work['id']
        with patch.object(generation,'render_page',side_effect=requests.exceptions.ConnectTimeout('UPSTREAM-PRIVATE-DETAIL')):
            response=self.client.post(f'/api/productions/{identity}/generate',json={'provider':'openai','apiKey':'TEST-SECRET','pages':[0]})
            self.assertEqual(response.status_code,202);failed=self.wait(identity)
        self.assertEqual(failed['job']['errorCode'],'provider_connect_timeout')
        self.assertEqual(failed['job']['errorType'],'ConnectTimeout');self.assertGreaterEqual(failed['job']['elapsedSeconds'],0)
        self.assertEqual(account.public()['balance'],1500)
        saved=(storage.folder('productions',identity)/'manifest.json').read_text()
        self.assertNotIn('UPSTREAM-PRIVATE-DETAIL',saved);self.assertNotIn('TEST-SECRET',saved)

    def test_preferences_persist_without_accepting_secrets(self):
        preferences={'provider':'codex','model':'gpt-image-2','size':'1024x1536','quality':'high'}
        self.assertEqual(self.client.patch('/api/account/preferences',json=preferences).status_code,400)
        self.assertNotIn('preferences',self.client.get('/api/account').get_json())
        self.assertEqual(self.client.patch('/api/account/preferences',json={**preferences,'apiKey':'DO-NOT-PERSIST'}).status_code,400)
        self.assertNotIn('DO-NOT-PERSIST',account.path().read_text())

    def test_credit_recovery_and_low_balance(self):
        work=self.create();identity=work['id']
        self.assertEqual(self.client.post(f'/api/productions/{identity}/generate',json={'provider':'openai','apiKey':'test','pages':list(range(9))}).status_code,400)
        account.reserve('interrupted',identity,2,work['title']);work['status']='generating';work['job']={'id':'interrupted','status':'generating','completed':0,'total':2};generation.save(work)
        generation.recover_jobs();self.assertEqual(account.public()['balance'],1500);self.assertFalse(account.get()['reservations']);generation.recover_jobs();self.assertEqual(account.public()['balance'],1500)
    def test_legacy_codex_rewrite_is_not_available(self):
        work=self.create()
        with patch.object(scenarios.provider,'generate_codex_text_core') as call:
            result=self.client.post(f"/api/productions/{work['id']}/rewrite",json={})
            self.assertEqual(result.status_code,404);call.assert_not_called()

if __name__=='__main__':unittest.main()
