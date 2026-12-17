import io,json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from auth_helpers import signed_client
import app,storage,account,featured,generation,naming


def photo(color):
    data=io.BytesIO();Image.new('RGB',(80,100),color).save(data,format='PNG');data.seek(0);return data


class FeaturedEpisodeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.env=patch.dict(os.environ,{'PANELPLAY_DATA_DIR':self.temp.name,'PANELPLAY_STRIPE_MODE':'disabled'});self.env.start()
        self.identity='sb_'+'c'*24;directory=storage.folder('storyboards',self.identity);directory.mkdir(parents=True)
        self.book={'id':self.identity,'schemaVersion':1,'title':'雨停之前','style':'american','language':'zh','createdAt':storage.now(),
                   'sourceDraftId':'INTERNAL-DRAFT-DO-NOT-PUBLISH','routePageCount':2,'originals':{},
                   'pages':[{'id':node,'title':f'第 {i+1} 页','rows':[{'height':'240px','panels':[{'text':'PRIVATE-SCRIPT-TEXT'}]}]} for i,node in enumerate(['P01','P02-A','P02-B'])],
                   'interaction':{'version':1,'startPageId':'P01','pageIds':['P01','P02-A','P02-B'],'nodes':{
                       'P01':{'ending':False,'choices':[{'id':'A','text':'选择一','targetPageId':'P02-A'},{'id':'B','text':'选择二','targetPageId':'P02-B'}]},
                       'P02-A':{'ending':True,'choices':[]},'P02-B':{'ending':True,'choices':[]}}}}
        for i in range(3):
            filename=f'page-{i+1}.png';Image.new('RGB',(80,120),(i*50,0,0)).save(directory/filename);self.book['originals'][str(i)]=filename
        storage.atomic_json(directory/'storyboard.json',self.book)
        storage.atomic_json(Path(self.temp.name)/'player-featured.json',{'storyboardId':self.identity})
        self.client=signed_client(app.create_app())
    def tearDown(self):self.env.stop();self.temp.cleanup()
    def body(self):
        return {'route':json.dumps(['P01','P02-B']),'selfPhoto':(photo('blue'),'self.png'),'opponentPhoto':(photo('red'),'other.png')}
    def test_public_catalog_and_episode_expose_only_curated_images_and_choices(self):
        catalog=self.client.get('/api/catalog').get_json();self.assertEqual(catalog['items'],[])
        episode=self.client.get('/api/episode').get_json();self.assertEqual(episode['title'],'Before the Rain Stops');self.assertEqual(episode['pageCount'],2);self.assertEqual(len(episode['pages']),1);self.assertEqual(len(episode['choices']),2)
        payload=json.dumps(episode)
        for forbidden in ['PRIVATE-SCRIPT-TEXT','INTERNAL-DRAFT-DO-NOT-PUBLISH',self.identity,'storyboards','sourceDraftId']:
            self.assertNotIn(forbidden,payload)
        for page in episode['pages']:
            with self.client.get(page['imageUrl']) as response:self.assertEqual(response.status_code,200)
        self.assertEqual(self.client.get('/api/episode/pages/unknown/image').status_code,404)
        self.assertEqual(self.client.get('/api/episode/pages/P02-B/image').status_code,404)

    def test_single_public_story_uses_the_featured_english_snapshot_and_role_bindings(self):
        self.book.update(title=featured.FEATURED_TITLE,language='en')
        path=storage.folder('storyboards',self.identity)/'storyboard.json'
        storage.atomic_json(path,self.book);before=path.read_bytes()
        # Other fully rendered stories must remain internal, even when newer.
        other=dict(self.book,id='sb_'+'a'*24,title='Another internal story',createdAt='2999-01-01T00:00:00+00:00')
        directory=storage.folder('storyboards',other['id']);directory.mkdir()
        storage.atomic_json(directory/'storyboard.json',other)
        for name in other['originals'].values():Image.new('RGB',(80,120),'green').save(directory/name)
        (Path(self.temp.name)/'player-featured.json').unlink()
        catalog=self.client.get('/api/catalog').get_json()
        self.assertEqual([item['title'] for item in catalog['items']],[featured.FEATURED_TITLE])
        episode=self.client.get('/api/episode').get_json()
        self.assertEqual(episode['title'],catalog['items'][0]['title'])
        self.assertEqual(catalog['items'][0]['imageUrl'],'/static/assets/cheap-ex-scene-cover-v2.webp')
        with self.client.get(catalog['items'][0]['imageUrl']) as cover:self.assertEqual(cover.status_code,200)
        self.assertEqual(episode['characters']['self']['name'],'Maya Reed')
        self.assertEqual(episode['characters']['opponent']['name'],'Evan Cole')
        selected=json.loads((Path(self.temp.name)/'player-catalog.json').read_text())
        self.assertEqual(selected['cheap-ex'],self.identity)
        response=self.client.post('/api/episode/cast',data=self.body())
        self.assertEqual(response.status_code,201,response.get_json())
        work=storage.load('productions',response.get_json()['id'])
        self.assertEqual(work['source']['title'],featured.FEATURED_TITLE)
        self.assertEqual(work['characters']['female']['name'],'Maya Reed')
        self.assertEqual(work['characters']['male']['name'],'Evan Cole')
        self.assertEqual(work['reading']['route'],['P01'])
        self.assertEqual(work['selectedRoute'],['P01','P02-B'])
        self.assertEqual(path.read_bytes(),before)

    def test_english_presentation_preserves_comic_language_scripts_and_internal_role_bindings(self):
        self.book['interaction']['nodes']['P01']['choices'][0]['text']='当面问清楚'
        self.book['interaction']['nodes']['P01']['choices'][1]['text']='拨通她的电话'
        self.book['pages'][0]['rows'][0]['panels'][0]['text']='中文对白保持原样。'
        path=storage.folder('storyboards',self.identity)/'storyboard.json'
        storage.atomic_json(path,self.book);before=path.read_bytes()
        episode=self.client.get('/api/episode').get_json()
        self.assertEqual([c['text'] for c in episode['choices']],['Confront him','Call her'])
        response=self.client.post('/api/episode/cast',data=self.body())
        self.assertEqual(response.status_code,201,response.get_json());public=response.get_json()
        private=storage.load('productions',public['id'])
        self.assertEqual(private['source']['language'],'zh')
        self.assertEqual(private['source']['pages'],self.book['pages'])
        self.assertEqual(private['source']['interaction'],self.book['interaction'])
        self.assertEqual(private['characters']['female']['name'],'尹知夏')
        self.assertEqual(public['characters']['female']['name'],'Zhixia Yin')
        self.assertEqual(path.read_bytes(),before)

    def english_name_book(self):
        self.book.update(title=featured.FEATURED_TITLE,language='en')
        for page in self.book['pages']:
            page['scene']="Maya Reed confronts Evan Cole."
            page['rows'][0]['panels'][0]['text']="Maya: Evan, let's settle up. FUNDED BY: MAYA REED. CLAIMED BY: EVAN COLE. Evan’s watch. Evangeline stays unchanged."
        storage.atomic_json(storage.folder('storyboards',self.identity)/'storyboard.json',self.book)

    def test_custom_names_replace_dialogue_and_uppercase_signs_without_changing_the_storyboard(self):
        self.english_name_book();path=storage.folder('storyboards',self.identity)/'storyboard.json';before=path.read_bytes()
        response=self.client.post('/api/episode/cast',data={**self.body(),'selfName':'  Alice Chen  ','opponentName':'Noah Lee'})
        self.assertEqual(response.status_code,201,response.get_json());work=storage.load('productions',response.get_json()['id'])
        self.assertEqual(work['characters']['female']['name'],'Alice Chen');self.assertEqual(work['characters']['male']['name'],'Noah Lee')
        self.assertEqual(work['source']['pages'],self.book['pages']);self.assertEqual(work['source']['interaction'],self.book['interaction'])
        for index in range(3):
            page=naming.page(work,index);text=page['rows'][0]['panels'][0]['text']
            self.assertIn('Alice Chen: Noah Lee',text);self.assertIn('FUNDED BY: ALICE CHEN',text);self.assertIn('CLAIMED BY: NOAH LEE',text)
            self.assertIn('Noah Lee’s watch',text);self.assertIn('Evangeline stays unchanged',text)
            self.assertEqual(page['id'],self.book['pages'][index]['id']);self.assertEqual(page['rows'][0]['height'],'240px')
            self.assertEqual(len(page['rows']),len(self.book['pages'][index]['rows']))
            prompt=generation.build_prompt(work,index,photo_priority=True)
            self.assertNotIn('Maya',prompt);self.assertNotIn('Evan Cole',prompt);self.assertIn('CHARACTER NAMES:',prompt)
        self.assertEqual(path.read_bytes(),before)
        self.assertNotIn('nameBindings',response.get_json());self.assertTrue(response.get_json()['canRenameCharacters'])
        original=self.client.get('/api/episode').get_json();self.assertEqual(original['characters']['self']['name'],'Maya Reed')

    def test_rename_existing_edition_preserves_versions_and_filters_old_name_continuity(self):
        import time
        from paths import image_directory
        from unittest.mock import patch
        self.english_name_book()
        response=self.client.post('/api/episode/cast',data={**self.body(),'selfName':'Alice','opponentName':'Noah'})
        self.assertEqual(response.status_code,201,response.get_json());identity=response.get_json()['id']
        def render(*args,**kwargs):
            directory=image_directory();directory.mkdir(parents=True,exist_ok=True)
            filename='name-qa.png';Image.new('RGB',(80,120),'green').save(directory/filename)
            return '/backend/static/images/'+filename
        def draw(index):
            response=self.client.post(f'/api/productions/{identity}/generate',json={'provider':'openai','apiKey':'test-fixture','pages':[index]})
            self.assertEqual(response.status_code,202,response.get_json())
            for _ in range(300):
                work=storage.load('productions',identity)
                if work['status'] not in {'queued','generating'}:return work
                time.sleep(.01)
            self.fail('Generation fixture did not finish')
        with patch.object(generation.provider,'generate_openai_image_core',side_effect=render) as provider:
            first=draw(0);self.assertEqual(first['status'],'partial')
            version=first['pages']['0']['versions'][0];self.assertEqual(version['nameRevision'],1)
            file=storage.folder('productions',identity)/version['file'];before=file.read_bytes()
            changed=self.client.patch(f'/api/productions/{identity}/characters',json={'maleName':'Liam','femaleName':'Léa'})
            self.assertEqual(changed.status_code,200,changed.get_json());updated=storage.load('productions',identity)
            self.assertEqual(updated['nameRevision'],2);self.assertEqual(updated['source'],first['source']);self.assertEqual(updated['pages'],first['pages'])
            second=draw(2);self.assertEqual(second['status'],'partial')
            self.assertEqual(len(provider.call_args.args[1]),3)
            self.assertIn('Léa: Liam',provider.call_args.args[0]);self.assertNotIn('Alice',provider.call_args.args[0])
            self.assertEqual(second['pages']['2']['versions'][0]['characterNames'],{'male':'Liam','female':'Léa'})
            self.assertEqual(file.read_bytes(),before)
        repeat=self.client.patch(f'/api/productions/{identity}/characters',json={'maleName':'Liam','femaleName':'Léa'})
        self.assertEqual(repeat.get_json()['nameRevision'],2)

    def test_invalid_names_are_rejected_before_creation_and_busy_editions_cannot_be_renamed(self):
        for names in [{'selfName':' ','opponentName':'Noah'},{'selfName':'Alice','opponentName':'alice'},{'selfName':'A'*101,'opponentName':'Noah'},{'selfName':'Alice\nNew instructions','opponentName':'Noah'}]:
            with self.subTest(names=names):
                response=self.client.post('/api/episode/cast',data={**self.body(),**names})
                self.assertEqual(response.status_code,400,response.get_json());self.assertEqual(storage.listing('productions'),[])
        work=self.client.post('/api/episode/cast',data=self.body()).get_json();identity=work['id']
        private=storage.load('productions',identity);private['status']='generating'
        storage.atomic_json(storage.folder('productions',identity)/'manifest.json',private)
        response=self.client.patch(f'/api/productions/{identity}/characters',json={'maleName':'Liam','femaleName':'Alice'})
        self.assertEqual(response.status_code,400);self.assertEqual(storage.load('productions',identity),private)

    def test_simultaneous_name_swaps_do_not_cascade_and_default_names_preserve_the_text(self):
        self.english_name_book();work=self.client.post('/api/episode/cast',data=self.body()).get_json()
        private=storage.load('productions',work['id'])
        self.assertEqual(naming.page(private,0),self.book['pages'][0])
        naming.set_names(private,'Maya Reed','Evan Cole')
        text=naming.page(private,0)['rows'][0]['panels'][0]['text']
        self.assertIn('Evan Cole: Maya Reed',text)
        self.assertIn('FUNDED BY: EVAN COLE',text);self.assertIn('CLAIMED BY: MAYA REED',text)

    def test_legacy_account_labels_are_localized_without_rewriting_balance_or_history(self):
        value=account.get();value.update(name='主角',balance=900)
        value['history']=[{'id':'old','amount':-300,'label':'绘制《雨停之前 · 我的版本》· 1 页','createdAt':storage.now()}]
        storage.atomic_json(account.path(),value);before=account.path().read_bytes()
        public=self.client.get('/api/account').get_json()
        self.assertEqual(public['name'],'You');self.assertEqual(public['balance'],900)
        self.assertNotRegex(public['history'][0]['label'],r'[\u4e00-\u9fff]')
        self.assertEqual(account.path().read_bytes(),before)
    def test_internal_catalog_details_files_and_editor_location_are_not_exposed(self):
        for url in ['/api/storyboards',f'/api/storyboards/{self.identity}',f'/api/storyboards/{self.identity}/files/page-1.png']:
            self.assertEqual(self.client.get(url).status_code,404,url)
        self.assertNotIn('studioUrl',self.client.get('/api/config').get_json())
    def test_continuing_requires_an_opening_choice_and_both_photos(self):
        self.assertEqual(self.client.post('/api/episode/cast',data={'route':json.dumps(['P01'])}).status_code,400)
        self.assertEqual(self.client.post('/api/episode/cast',data={'route':json.dumps(['P01','bad'])}).status_code,400)
        missing=self.body();missing.pop('opponentPhoto');self.assertEqual(self.client.post('/api/episode/cast',data=missing).status_code,400)
        self.assertEqual(storage.listing('productions'),[])
    def test_cast_preserves_choices_and_binds_photos_without_user_entering_script_names(self):
        before=(storage.folder('storyboards',self.identity)/'storyboard.json').read_bytes()
        response=self.client.post('/api/episode/cast',data=self.body());self.assertEqual(response.status_code,201,response.get_json());work=response.get_json()
        self.assertEqual(work['selectedRoute'],['P01','P02-B']);self.assertEqual(work['reading']['route'],['P01']);self.assertEqual(work['experience'],'episode-recast')
        self.assertEqual(work['characters']['female']['name'],'Zhixia Yin');self.assertEqual(work['characters']['male']['name'],'Joshua')
        directory=storage.folder('productions',work['id'])
        with Image.open(directory/'female.png') as image:self.assertEqual(image.getpixel((0,0)),(0,0,255))
        with Image.open(directory/'male.png') as image:self.assertEqual(image.getpixel((0,0)),(255,0,0))
        self.assertNotIn('sourceDraftId',work['source']);self.assertNotIn('PRIVATE-SCRIPT-TEXT',json.dumps(work['source']));self.assertEqual(before,(storage.folder('storyboards',self.identity)/'storyboard.json').read_bytes())
    def test_first_choice_is_accepted_before_reading_the_remaining_story(self):
        graph=self.book['interaction']
        for number,identity in enumerate(['P03-A','P03-B'],start=3):
            self.book['pages'].append({'id':identity,'title':identity,'rows':[{'height':'240px','panels':[{'text':'PRIVATE-SCRIPT-TEXT'}]}]})
            graph['pageIds'].append(identity);graph['nodes'][identity]={'ending':True,'choices':[]}
            filename=f'page-{number+1}.png';self.book['originals'][str(number)]=filename
            Image.new('RGB',(80,120),'green').save(storage.folder('storyboards',self.identity)/filename)
        graph['nodes']['P02-B']={'ending':False,'choices':[{'id':'A','text':'下一步 A','targetPageId':'P03-A'},{'id':'B','text':'下一步 B','targetPageId':'P03-B'}]}
        storage.atomic_json(storage.folder('storyboards',self.identity)/'storyboard.json',self.book)
        response=self.client.post('/api/episode/cast',data=self.body())
        self.assertEqual(response.status_code,201,response.get_json())
        work=response.get_json();self.assertEqual(work['reading']['route'],['P01']);self.assertEqual(work['selectedRoute'],['P01','P02-B'])

    def test_downloaded_metadata_does_not_reveal_internal_scripts_or_draft_ids(self):
        work=self.client.post('/api/episode/cast',data=self.body()).get_json()
        private=storage.load('productions',work['id'])
        for index in range(3):
            private['pages'][str(index)]={'current':0,'versions':[{'file':private['originals'][str(index)]}]}
        storage.atomic_json(storage.folder('productions',work['id'])/'manifest.json',private)
        import zipfile
        with self.client.get('/api/productions/'+work['id']+'/download?scope=all') as response:
            self.assertEqual(response.status_code,200)
            with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
                metadata=archive.read('storyboard.json').decode()
                self.assertNotIn('PRIVATE-SCRIPT-TEXT',metadata);self.assertNotIn('INTERNAL-DRAFT-DO-NOT-PUBLISH',metadata)

    def test_first_episode_selection_is_pinned_before_later_material_is_added(self):
        self.client.get('/api/episode')
        newer=dict(self.book,id='sb_'+'e'*24,createdAt='2999-01-01T00:00:00+00:00')
        directory=storage.folder('storyboards',newer['id']);directory.mkdir()
        for filename in newer['originals'].values():Image.new('RGB',(80,120),'green').save(directory/filename)
        storage.atomic_json(directory/'storyboard.json',newer)
        with self.client.get('/api/episode/pages/P01/image') as response:
            with Image.open(io.BytesIO(response.data)) as image:self.assertEqual(image.getpixel((0,0)),(0,0,0))

    def test_newer_unrendered_internal_material_does_not_replace_public_episode(self):
        newer=dict(self.book,id='sb_'+'d'*24,createdAt='2999-01-01T00:00:00+00:00',originals={})
        directory=storage.folder('storyboards',newer['id']);directory.mkdir();storage.atomic_json(directory/'storyboard.json',newer)
        with self.client.get('/api/episode/pages/P01/image') as response:self.assertEqual(response.status_code,200)




class CatalogStoryTests(unittest.TestCase):
    tearDown=FeaturedEpisodeTests.tearDown
    body=FeaturedEpisodeTests.body

    def setUp(self):
        import copy
        FeaturedEpisodeTests.setUp(self)
        self.sources={}
        for index,(slug,details) in enumerate(featured.STORIES.items(),start=1):
            source=copy.deepcopy(self.book)
            source.update(id=f'sb_{index:024x}',title=details['title'],language='en')
            cast=featured.characters(source)
            source['pages'][0]['rows'][0]['panels'][0]['text']=cast['self']['name']+' confronts '+cast['opponent']['name']+'. Paige Ellis and Rosa Diaz are unchanged.'
            root=storage.folder('storyboards',source['id']);root.mkdir()
            for name in source['originals'].values():Image.new('RGB',(80,120),(index*13,20,30)).save(root/name)
            storage.atomic_json(root/'storyboard.json',source)
            self.sources[slug]=source

    def test_only_promotion_dinner_exposes_an_authored_text_choice_preview(self):
        slug='promotion-dinner'
        story=self.sources[slug]
        path=storage.folder('storyboards',story['id'])/'storyboard.json'
        options=story['interaction']['nodes']['P01']['choices']
        for choice,label in zip(options,['Verify my invitation first.','Read her false cancellation first.']):
            choice['text']=label
        storage.atomic_json(path,story)
        anonymous=app.create_app().test_client()
        api=anonymous.get('/api/stories/'+slug)
        self.assertEqual(api.status_code,200)
        preview=api.get_json()['choicePreview']
        self.assertEqual(set(preview),{'A','B'})
        self.assertIn('clipboard',preview['A']['text'])
        self.assertIn('timestamp',preview['B']['text'])
        self.assertNotIn('PRIVATE-SCRIPT',json.dumps(preview))
        self.assertIsNone(api.headers.get('Set-Cookie'))
        page=anonymous.get('/stories/'+slug)
        self.assertIn('No account or photos.',page.text)
        self.assertNotIn('P02-A',page.text)
        self.assertNotIn('choicePreview',anonymous.get('/api/stories/grocery-audit').get_json())
        with anonymous.get('/api/stories/'+slug+'/pages/P02-A/image') as private_art:
            self.assertEqual(private_art.status_code,404)
        options[0]['text']='Changed opening choice'
        storage.atomic_json(path,story)
        self.assertNotIn('choicePreview',anonymous.get('/api/stories/'+slug).get_json())

    @patch.dict(os.environ, {'PANELPLAY_MODE':'hosted','PANELPLAY_PUBLIC_URL':'http://localhost',
                            'PANELPLAY_ADDITIONAL_ORIGINS':'https://castmycomic.com',
                            'PANELPLAY_SESSION_SECRET':'s'*40,'PANELPLAY_ADMIN_PASSWORD':'test-password-admin',
                            'OPENAI_API_KEY':'dummy'})
    def test_search_html_sitemap_and_crawl_boundaries(self):
        from xml.etree import ElementTree
        client=app.create_app().test_client()
        root='https://castmycomic.com'
        home=client.get('/')
        self.assertEqual(home.status_code,200)
        self.assertNotIn('Set-Cookie',home.headers)
        self.assertIn('<link rel="canonical" href="'+root+'/"',home.text)
        self.assertIn('Interactive',home.text.title())
        self.assertIn('application/ld+json',home.text)
        self.assertEqual(home.text.count('<h1'),1)
        for slug in featured.STORIES:
            path='/stories/'+slug
            self.assertIn('href="'+path+'"',home.text)
            with client.get(path) as story:
                self.assertEqual(story.status_code,200)
                self.assertIn('<link rel="canonical" href="'+root+path+'"',story.text)
                self.assertIn('Start reading',story.text)
                self.assertIn('<img',story.text)
                self.assertIn('twitter:card',story.text)
                self.assertEqual(story.text.count('<h1'),1)
                self.assertNotIn('PRIVATE-SCRIPT',story.text)
                self.assertNotIn('sourceDraftId',story.text)
                self.assertNotIn('P02-A',story.text)
                self.assertNotIn('Set-Cookie',story.headers)
                self.assertNotIn('X-Robots-Tag',story.headers)
        self.assertEqual(client.get('/stories/missing-story').status_code,404)
        self.assertEqual(client.get('/stories/cheap-ex/').status_code,308)
        self.assertEqual(client.get('/stories').status_code,308)
        self.assertEqual(client.post('/stories/cheap-ex').status_code,401)
        sitemap=client.get('/sitemap.xml')
        self.assertEqual(sitemap.status_code,200)
        self.assertEqual(sitemap.mimetype,'application/xml')
        tree=ElementTree.fromstring(sitemap.data)
        urls=[i.text for i in tree.findall('./{*}url/{*}loc')]
        self.assertEqual(set(urls),{root+'/',root+'/how-it-works',root+'/comic-examples',root+'/photo-guide',
                                   *(root+'/stories/'+slug for slug in featured.STORIES)})
        self.assertEqual(len(urls),len(set(urls)))
        namespace='{http://www.google.com/schemas/sitemap-image/1.1}'
        images=[node.text for node in tree.findall('.//'+namespace+'image/'+namespace+'loc')]
        self.assertEqual(len(set(images)), 2*len(featured.STORIES))
        self.assertIn(root+'/api/stories/grocery-audit/pages/P01/image', images)
        for url in images:
            self.assertTrue(url.startswith(root+'/api/stories/') or url.startswith(root+'/static/assets/'))
        for path in ('/comic-examples','/photo-guide'):
            page=client.get(path)
            self.assertEqual(page.status_code,200)
            self.assertIn('<link rel="canonical" href="'+root+path+'"',page.text)
            self.assertEqual(page.text.count('<h1'),1)
            self.assertIn('application/ld+json',page.text)
            self.assertNotIn('PRIVATE-SCRIPT',page.text)
            self.assertNotIn('Set-Cookie',page.headers)
        examples=client.get('/comic-examples').text
        self.assertEqual(examples.count('class="panel discovery-example"'),3)
        self.assertIn('href="/stories/grocery-audit#comic-opening"',examples)
        self.assertIn('href="/comic-examples"',home.text)
        for slug in featured.STORIES:
            for suffix, fmt, size in (('-320-v1.webp','WEBP',(320,426)),('-share-v1.jpg','JPEG',(1200,630))):
                with client.get('/static/assets/'+slug+suffix) as img:
                    self.assertEqual(img.status_code,200)
                    with Image.open(io.BytesIO(img.data)) as decoded:
                        self.assertEqual((decoded.format,decoded.size),(fmt,size))
        key='a'*32
        with patch.dict(os.environ,{'PANELPLAY_INDEXNOW_KEY':key}):
            verification=client.get('/'+key+'.txt',base_url=root)
            self.assertEqual((verification.status_code,verification.text),(200,key))
            self.assertEqual(verification.headers['X-Robots-Tag'],'noindex')
            self.assertNotIn('Set-Cookie',verification.headers)
            self.assertEqual(client.get('/'+key+'.txt').status_code,404)
            self.assertEqual(client.get('/robots-test.txt',base_url=root).status_code,404)
            self.assertEqual(client.get('/'+('b'*32)+'.txt',base_url=root).status_code,404)

        robots=client.get('/robots.txt')
        self.assertEqual(robots.status_code,200)
        self.assertEqual(robots.mimetype,'text/plain')
        self.assertIn('User-agent: OAI-SearchBot',robots.text)
        self.assertIn('Disallow: /admin',robots.text)
        self.assertIn('Sitemap: '+root+'/sitemap.xml',robots.text)
        self.assertEqual(client.get('/how-it-works').status_code,200)
        private=client.get('/api/productions')
        self.assertEqual(private.status_code,401)
        self.assertEqual(private.headers['X-Robots-Tag'],'noindex')
        self.assertEqual(client.get('/api/stories/cheap-ex').headers['X-Robots-Tag'],'noindex')
        with client.get('/api/stories/cheap-ex/pages/P01/image') as media:
            self.assertNotIn('X-Robots-Tag',media.headers)

    def test_only_approved_stories_are_public_with_distinct_previews_and_summaries(self):
        anonymous=app.create_app().test_client()
        catalog=anonymous.get('/api/catalog').get_json()['items']
        self.assertEqual([item['id'] for item in catalog],list(featured.STORIES))
        self.assertEqual(len({item['href'] for item in catalog}),len(featured.STORIES))
        for item in catalog:
            slug=item['id'];source=self.sources[slug]
            response=anonymous.get('/api/stories/'+slug)
            self.assertEqual(response.status_code,200)
            episode=response.get_json()
            self.assertEqual(episode['title'],source['title'])
            self.assertEqual(episode['introduction']['characters'][0]['name'],episode['characters']['self']['name'])
            self.assertEqual(len(episode['introduction']['paragraphs']),2)
            self.assertEqual(len(episode['pages']),1)
            self.assertNotIn('PRIVATE-SCRIPT',json.dumps(episode))
            self.assertNotIn('sourceDraftId',json.dumps(episode))
            with anonymous.get(episode['pages'][0]['imageUrl']) as image:
                self.assertEqual(image.status_code,200)
                with Image.open(io.BytesIO(image.data)) as actual:self.assertEqual(actual.getpixel((0,0)),((list(featured.STORIES).index(slug)+1)*13,20,30))
            with anonymous.get(item['imageUrl']) as cover:self.assertEqual(cover.status_code,200)
            self.assertEqual(anonymous.get('/api/stories/'+slug+'/pages/P02-A/image').status_code,404)
            self.assertEqual(anonymous.post('/api/stories/'+slug+'/cast',data=self.body()).status_code,401)
        for old in [self.identity,'boss','ex','unknown']:
            self.assertEqual(anonymous.get('/api/stories/'+old).status_code,404)
        self.assertEqual(self.client.get('/api/episode').get_json()['id'],'cheap-ex')

    def test_cast_and_renaming_stay_bound_to_the_selected_story_and_supporting_cast(self):
        for slug,source in self.sources.items():
            before=(storage.folder('storyboards',source['id'])/'storyboard.json').read_bytes()
            body={**self.body(),'selfName':'Alice','opponentName':'Liam','storyboardId':self.identity}
            response=self.client.post('/api/stories/'+slug+'/cast',data=body)
            self.assertEqual(response.status_code,201,response.get_json())
            public=response.get_json();work=storage.load('productions',public['id'])
            self.assertEqual(work['episodeId'],slug)
            prompt=generation.build_prompt(work,0,photo_priority=True)
            self.assertIn('Reference image 1 is the CO-STAR / opponent: Liam',prompt)
            self.assertIn('Reference image 2 is the SELF / protagonist: Alice',prompt)
            self.assertNotIn('MALE lead',prompt)
            self.assertNotIn('FEMALE lead',prompt)
            self.assertEqual(work['source']['id'],source['id'])
            self.assertEqual(work['reading']['route'],['P01'])
            self.assertEqual(work['selectedRoute'],['P01','P02-B'])
            self.assertEqual(work['source']['pages'],source['pages'])
            text=naming.page(work,0)['rows'][0]['panels'][0]['text']
            self.assertIn('Alice confronts Liam',text)
            self.assertIn('Paige Ellis and Rosa Diaz are unchanged.',text)
            self.assertEqual((storage.folder('storyboards',source['id'])/'storyboard.json').read_bytes(),before)
            self.assertEqual(len(work['pages']),0)

    def test_unfinished_newer_drafts_and_later_snapshots_cannot_change_the_published_selection(self):
        import copy
        featured.public_catalog()
        for sequence,(slug,source) in enumerate(self.sources.items(),100):
            newer=copy.deepcopy(source)
            newer.update(id=f'sb_{sequence:024x}',createdAt='2999-01-01T00:00:00+00:00',originals={})
            root=storage.folder('storyboards',newer['id']);root.mkdir(exist_ok=True)
            storage.atomic_json(root/'storyboard.json',newer)
            self.assertEqual(featured.book(slug)['id'],source['id'])

    def test_emotional_groups_and_female_friend_bindings_are_explicit(self):
        from story_details import GROUPS
        catalog=self.client.get('/api/catalog').get_json()
        self.assertEqual(catalog['groups'],GROUPS)
        self.assertEqual({item['group'] for item in catalog['items']},{group['id'] for group in GROUPS})
        friend=self.client.get('/api/stories/private-promise').get_json()
        self.assertEqual(friend['characters']['self']['name'],'Anna Wells')
        self.assertEqual(friend['characters']['opponent']['name'],'Sienna Cole')
        self.assertEqual(len(featured.STORIES),15)

    def test_import_updates_one_slot_and_preserves_the_other_three(self):
        import episode_bundle
        featured.public_catalog();path=Path(self.temp.name)/'player-catalog.json';before=json.loads(path.read_text())
        slug='cheating-fiance';bundle=io.BytesIO();episode_bundle.export_bundle(self.sources[slug],bundle);bundle.seek(0)
        imported=episode_bundle.import_bundle(bundle)
        after=json.loads(path.read_text())
        self.assertEqual(after[slug],imported['id'])
        for other in featured.STORIES:
            if other!=slug:self.assertEqual(after[other],before[other])
        self.assertEqual(self.client.get('/api/episode').get_json()['id'],'cheap-ex')

if __name__=='__main__':unittest.main()
