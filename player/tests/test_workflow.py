import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile
import base64
import hashlib
from email.parser import BytesParser
from email.policy import default as email_policy
import httpx
from openai import OpenAI as ActualOpenAI
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from auth_helpers import signed_client
import app
import generation
import storage
import provider
from paths import image_directory


def photo(color='navy'):
    output=io.BytesIO()
    Image.new('RGB',(80,100),color).save(output,format='PNG')
    output.seek(0)
    return output


class WorkflowTests(unittest.TestCase):
    def test_branch_metadata_survives_photos_and_references_follow_parent_not_adjacent_page(self):
        book=storage.load('storyboards',self.sid)
        book['pages'].append(book['pages'][0])
        book['interaction']={'version':1,'startPageId':'a','pageIds':['a','b','c'],'nodes':{
            'a':{'ending':False,'choices':[{'id':'A','text':'第一条路','targetPageId':'b'},{'id':'B','text':'第二条路','targetPageId':'c'}]},
            'b':{'ending':True,'choices':[]},'c':{'ending':True,'choices':[]}}}
        storage.atomic_json(self.root/'storyboards'/self.sid/'storyboard.json',book)
        response=self.create();self.assertEqual(response.status_code,201,response.get_json())
        work=response.get_json()
        self.assertEqual(work['source']['interaction'],book['interaction'])
        work['pages']={'0':{'versions':[{'file':'parent.png'}]},'1':{'versions':[{'file':'alternate.png'}]}}
        self.assertEqual(generation.reference_predecessor(work,2),0)
        self.assertIsNone(generation.reference_predecessor(work,0))
        self.assertIn('alternate outcomes',generation.build_prompt(work,2))

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.env=patch.dict(os.environ,{'PANELPLAY_DATA_DIR':self.temp.name,'PANELPLAY_STRIPE_MODE':'disabled'})
        self.env.start()
        self.root=Path(self.temp.name)
        self.sid='sb_'+'a'*24
        directory=self.root/'storyboards'/self.sid
        directory.mkdir(parents=True)
        self.book={'id':self.sid,'schemaVersion':1,'title':'测试分镜','style':'watercolor','language':'zh',
                   'createdAt':storage.now(),'originals':{'0':'page-1.png'},
                   'pages':[{'title':f'第 {i+1} 页','rows':[{'height':'180px','panels':[{'text':'男主与女主在门口对话。'}]}]} for i in range(2)]}
        storage.atomic_json(directory/'storyboard.json',self.book)
        Image.new('RGB',(100,150),'white').save(directory/'page-1.png')
        self.client=signed_client(app.create_app())

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def create(self, **overrides):
        body={'storyboardId':self.sid,'title':'我们的漫画','maleName':'男主','femaleName':'女主',
              'malePhoto':(photo(),'male.png'),'femalePhoto':(photo('maroon'),'female.png')}
        body.update(overrides)
        return self.client.post('/api/productions',data=body,content_type='multipart/form-data')

    def fake_render(self,manifest,index,settings):
        directory=image_directory();directory.mkdir(exist_ok=True)
        filename=f'test-{time.time_ns()}.png'
        Image.new('RGB',(64,96),'blue').save(directory/filename)
        return '/backend/static/images/'+filename

    def wait_done(self,identity):
        for _ in range(200):
            data=self.client.get('/api/productions/'+identity).get_json()
            if data['status'] not in {'queued','generating'}:return data
            time.sleep(.01)
        self.fail('Background job did not finish')

    def generate(self,identity,body=None):
        result=self.client.post('/api/productions/'+identity+'/generate',json=body or {'provider':'openai','apiKey':'TEST-SECRET','model':'gpt-image-2'})
        self.assertEqual(result.status_code,202,result.get_json())
        return self.wait_done(identity)

    def test_upload_validation_and_source_snapshot(self):
        result=self.create()
        self.assertEqual(result.status_code,201,result.get_json())
        work=result.get_json()
        with self.client.get(work['characters']['male']['photoUrl']) as response:
            self.assertEqual(response.status_code,200)
        with Image.open(storage.folder('productions',work['id'])/'male.png') as saved:
            self.assertEqual(saved.format,'PNG')
        self.book['pages'][0]['rows'][0]['panels'][0]['text']='上游修改'
        storage.atomic_json(self.root/'storyboards'/self.sid/'storyboard.json',self.book)
        saved=self.client.get('/api/productions/'+work['id']).get_json()
        self.assertNotIn('rows',saved['source']['pages'][0])
        self.assertNotEqual(storage.load('productions',work['id'])['source']['pages'][0]['rows'][0]['panels'][0]['text'],'上游修改')
        self.assertEqual(self.create(femalePhoto=(io.BytesIO(b'not an image'),'fake.png')).status_code,400)
        self.assertEqual(self.create(maleName='同一人',femaleName='同一人').status_code,400)
        self.assertEqual(len(storage.listing('productions')),1)

    def test_generation_failure_resume_versions_and_export(self):
        identity=self.create().get_json()['id']
        def fail_second(manifest,index,settings):
            if index==1:raise RuntimeError('upstream failed')
            return self.fake_render(manifest,index,settings)
        with patch.object(generation,'render_page',side_effect=fail_second):
            failed=self.generate(identity)
        self.assertEqual(failed['status'],'failed')
        self.assertEqual(len(failed['pages']['0']['versions']),1)
        self.assertNotIn('1',failed['pages'])
        with patch.object(generation,'render_page',side_effect=self.fake_render) as render:
            complete=self.generate(identity)
            self.assertEqual([call.args[1] for call in render.call_args_list],[1])
        self.assertEqual(complete['status'],'completed')
        with patch.object(generation,'render_page',side_effect=self.fake_render):
            regenerated=self.generate(identity,{'provider':'openai','apiKey':'TEST-SECRET','pages':[0]})
        self.assertEqual(len(regenerated['pages']['0']['versions']),2)
        result=self.client.patch(f'/api/productions/{identity}/pages/0',json={'version':0})
        self.assertEqual(result.status_code,200)
        self.assertEqual(storage.load('productions',identity)['pages']['0']['current'],0)
        self.assertNotIn('TEST-SECRET',(storage.folder('productions',identity)/'manifest.json').read_text())
        download=self.client.get('/api/productions/'+identity+'/download')
        self.assertEqual(download.status_code,200)
        with zipfile.ZipFile(io.BytesIO(download.data)) as archive:
            self.assertEqual(set(archive.namelist()),{'page-01.png','page-02.png','storyboard.json'})
        self.assertEqual(self.client.delete('/api/productions/'+identity).status_code,200)
        self.assertEqual(self.client.get('/api/productions/'+identity).status_code,404)

    def test_casting_prompt_reference_order_and_grid(self):
        identity=self.create().get_json()['id']
        work=storage.load('productions',identity)
        with patch.object(generation.provider,'generate_codex_image_core',return_value='test') as render:
            generation.render_page(work,0,{'provider':'codex','model':'gpt-image-2','size':'1024x1536','quality':'low'})
        prompt,refs=render.call_args.args
        self.assertIn('MALE lead: 男主',prompt)
        self.assertIn('FEMALE lead: 女主',prompt)
        self.assertIn(work['source']['pages'][0]['rows'][0]['panels'][0]['text'],prompt)
        self.assertTrue(refs[0].endswith('male.png'))
        self.assertTrue(refs[1].endswith('female.png'))
        self.assertIn('.grid-',refs[2])
        self.assertTrue(refs[3].endswith('original-1.png'))
        self.assertFalse(Path(refs[2]).exists())
        self.assertEqual(generation.sketch(work['source']['pages'][0],'1024x1536').size,(1024,1536))

    def test_openai_multipart_contains_both_exact_uploaded_photos_and_layout_without_original_cast(self):
        identity=self.create().get_json()['id'];work=storage.load('productions',identity)
        expected=[]
        for role in ['male','female']:
            with Image.open(storage.folder('productions',identity)/work['characters'][role]['photo']) as image:
                expected.append(hashlib.sha256(image.convert('RGB').tobytes()).hexdigest())
        captured={}
        def intercept(request):
            captured['path']=request.url.path
            mime=BytesParser(policy=email_policy).parsebytes(('Content-Type: '+request.headers['content-type']+'\r\nMIME-Version: 1.0\r\n\r\n').encode()+request.read())
            images=[]
            for part in mime.iter_parts():
                name=part.get_param('name',header='content-disposition');raw=part.get_payload(decode=True)
                if part.get_filename():
                    self.assertEqual(name,'image[]')
                    with Image.open(io.BytesIO(raw)) as image:
                        images.append(hashlib.sha256(image.convert('RGB').tobytes()).hexdigest())
                elif name=='prompt':captured['prompt']=raw.decode()
            captured['images']=images
            return httpx.Response(200,json={'created':0,'data':[{'b64_json':base64.b64encode(photo('green').read()).decode()}]})
        def client(**kwargs):return ActualOpenAI(**kwargs,http_client=httpx.Client(transport=httpx.MockTransport(intercept)))
        with patch.object(provider,'OpenAI',side_effect=client):
            generation.render_page(work,0,{'provider':'openai','apiKey':'fixture','baseUrl':'https://example.invalid/v1','model':'gpt-image-2','size':'1024x1536','quality':'medium'})
        self.assertEqual(captured['path'],'/v1/images/edits')
        self.assertEqual(len(captured['images']),3)
        self.assertEqual(captured['images'][:2],expected)
        self.assertIn('Identity consistency is required in EVERY panel',captured['prompt'])
        self.assertIn('There is no original-cast comic reference',captured['prompt'])
        self.assertIn('MALE lead: 男主',captured['prompt']);self.assertIn('FEMALE lead: 女主',captured['prompt'])
        self.assertEqual(list(storage.folder('productions',identity).glob('.grid-*')),[])

    def test_unreadable_role_photo_stops_before_openai_request_instead_of_dropping_attachment(self):
        identity=self.create().get_json()['id'];work=storage.load('productions',identity)
        (storage.folder('productions',identity)/'female.png').write_bytes(b'corrupt fixture')
        with patch.object(provider,'OpenAI') as client:
            with self.assertRaises(provider.ReferenceImageError):
                generation.render_page(work,0,{'provider':'openai','apiKey':'fixture','baseUrl':'https://example.invalid/v1','model':'gpt-image-2','size':'1024x1536','quality':'medium'})
        client.assert_not_called()
        self.assertEqual(list(storage.folder('productions',identity).glob('.grid-*')),[])

    def test_openai_does_not_reuse_legacy_wrong_faces_as_continuity(self):
        identity=self.create().get_json()['id'];work=storage.load('productions',identity)
        work['pages']['0']={'current':0,'versions':[{'file':work['originals']['0']}]}
        settings={'provider':'openai','apiKey':'fixture','baseUrl':'https://example.invalid/v1','model':'gpt-image-2','size':'1024x1536','quality':'medium'}
        with patch.object(provider,'generate_openai_image_core',return_value='fixture') as render:
            generation.render_page(work,1,settings)
            self.assertEqual(len(render.call_args.args[1]),3)
            work['pages']['0']['versions'][0]['referencePolicy']=generation.PHOTO_REFERENCE_POLICY
            generation.render_page(work,1,settings)
            self.assertEqual(len(render.call_args.args[1]),4)

    def test_openai_job_records_reference_counts_and_keeps_them_with_each_image_version(self):
        identity=self.create().get_json()['id']
        def result(*args,**kwargs):return self.fake_render(None,0,None)
        with patch.object(provider,'generate_openai_image_core',side_effect=result):
            first=self.generate(identity,{'provider':'openai','apiKey':'fixture','baseUrl':'https://example.invalid/v1','pages':[0]})
            audit=first['job']['referenceAudit']
            self.assertEqual(audit['imageCount'],3);self.assertEqual(audit['characterPhotoCount'],2)
            self.assertEqual(audit['originalComicCount'],0);self.assertEqual(audit['apiHost'],'api.openai.com')
            self.assertEqual(audit['status'],'response_received')
            self.assertEqual(first['pages']['0']['versions'][0]['referencePolicy'],generation.PHOTO_REFERENCE_POLICY)
            second=self.generate(identity,{'provider':'openai','apiKey':'fixture','pages':[1]})
            self.assertEqual(second['job']['referenceAudit']['imageCount'],4)
            self.assertEqual(second['job']['referenceAudit']['continuityImageCount'],1)

    def test_recover_interrupted_jobs_and_access_boundaries(self):
        work=self.create().get_json()
        identity=work['id']
        manifest=storage.load('productions',identity)
        manifest.update(status='generating',job={'status':'generating','completed':0,'total':2})
        generation.save(manifest)
        generation.recover_jobs()
        self.assertEqual(storage.load('productions',identity)['status'],'interrupted')
        self.assertEqual(self.client.get('/api/storyboards',headers={'Origin':'https://evil.example'}).status_code,403)
        self.assertEqual(self.client.get('/api/storyboards',base_url='http://evil.example').status_code,403)
        self.assertEqual(self.client.get('/api/storyboards',environ_base={'REMOTE_ADDR':'192.0.2.2'}).status_code,403)
        self.assertEqual(self.client.get(f'/api/productions/{identity}/files/manifest.json').status_code,404)
        self.assertNotEqual(self.client.get('/api/storyboards/../../etc/passwd').status_code,200)
        self.assertEqual(self.client.post('/api/productions/'+identity+'/generate',json={'provider':'openai','apiKey':'TEST','pages':[-1]}).status_code,400)


if __name__=='__main__':unittest.main()
