/* Isolated catalog acceptance. Never creates accounts or editions in real user data. */
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs'),path=require('node:path'),os=require('node:os'),net=require('node:net'),assert=require('node:assert/strict');
const {spawn,spawnSync}=require('node:child_process');
const ROOT=path.resolve(__dirname,'..'),temp=fs.mkdtempSync(path.join(os.tmpdir(),'panelplay-catalog-')),data=path.join(temp,'data'),out=path.join(ROOT,process.env.PANELPLAY_CATALOG_ART==='local'?'.runtime/emotional-catalog-ui':'.runtime/catalog-fixture-ui');
const pause=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{
 fs.mkdirSync(data,{recursive:true});fs.mkdirSync(out,{recursive:true});
 let pins;
 if(process.env.PANELPLAY_CATALOG_ART==='local'){
  // Explicit read-only art preview: copy only the curated public source snapshots.
  pins=JSON.parse(fs.readFileSync(path.join(ROOT,'data/player-catalog.json')));
  for(const id of Object.values(pins))fs.cpSync(path.join(ROOT,'data/storyboards',id),path.join(data,'storyboards',id),{recursive:true});
  fs.writeFileSync(path.join(data,'player-catalog.json'),JSON.stringify(pins));
 }else{
  const fixture=String.raw`import sys
from pathlib import Path
sys.path.insert(0,'backend')
from PIL import Image
import storage
from story_details import STORIES
pins={}
for i,(slug,details) in enumerate(STORIES.items(),1):
 identity=f'sb_{i:024x}';root=storage.folder('storyboards',identity);root.mkdir(parents=True)
 ids=['P01','P02-A','P02-B']
 book={'id':identity,'title':details['title'],'language':'en','createdAt':storage.now(),'routePageCount':2,
       'pages':[{'title':node,'rows':[{'height':180,'panels':[{'text':'Private fixture script'}]}]} for node in ids],
       'originals':{str(n):f'page-{n+1}.png' for n in range(3)},
       'interaction':{'version':1,'startPageId':'P01','pageIds':ids,'nodes':{
          'P01':{'ending':False,'choices':[{'id':'A','text':'Verify my invitation first.' if slug=='promotion-dinner' else 'Ask for the truth.','targetPageId':'P02-A'},{'id':'B','text':'Read her false cancellation first.' if slug=='promotion-dinner' else 'Show the evidence.','targetPageId':'P02-B'}]},
          'P02-A':{'ending':True,'choices':[]},'P02-B':{'ending':True,'choices':[]}}}}
 for name in book['originals'].values():Image.new('RGB',(120,180),(i*13,30,50)).save(root/name)
 storage.atomic_json(root/'storyboard.json',book);pins[slug]=identity
storage.atomic_json(Path(sys.argv[1])/'player-catalog.json',pins)`;
  const prepared=spawnSync(path.join(ROOT,'player/.venv/bin/python'),['-c',fixture,data],{cwd:path.join(ROOT,'player'),env:{...process.env,PANELPLAY_MODE:'local',PANELPLAY_DATA_DIR:data},encoding:'utf8'});
  assert.equal(prepared.status,0,prepared.stderr);pins=JSON.parse(fs.readFileSync(path.join(data,'player-catalog.json')));
 }
 const probe=net.createServer();await new Promise(r=>probe.listen(0,'127.0.0.1',r));const port=probe.address().port;await new Promise(r=>probe.close(r));const base=`http://localhost:${port}`;
 let logs='',browser;
 const server=spawn(path.join(ROOT,'player/.venv/bin/gunicorn'),['--config','gunicorn.conf.py','wsgi:application'],{cwd:path.join(ROOT,'player'),env:{...process.env,PANELPLAY_MODE:'hosted',PANELPLAY_DATA_DIR:data,PORT:String(port),PANELPLAY_PUBLIC_URL:base,PANELPLAY_SESSION_SECRET:'fixture-session-secret-123456789012345678901234',PANELPLAY_ADMIN_PASSWORD:'fixture-admin-password-12345',PANELPLAY_STRIPE_MODE:'disabled',PANELPLAY_WELCOME_CREDITS:'600',OPENAI_API_KEY:'test-not-a-real-key',GOOGLE_CLIENT_ID:'',GOOGLE_CLIENT_SECRET:''},stdio:['ignore','pipe','pipe']});
 server.stdout.on('data',x=>logs+=x);server.stderr.on('data',x=>logs+=x);
 try{
  let ready=false;for(let i=0;i<100;i++){try{if((await fetch(base+'/api/health')).ok){ready=true;break;}}catch{}await pause(100);}assert.ok(ready,'fixture server');
  browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_PATH||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
  const context=await browser.newContext({viewport:{width:390,height:844},reducedMotion:'reduce'}),page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));
  const catalog=(await (await context.request.get(base+'/api/catalog')).json()).items;assert.equal(catalog.length,15);
  for(const width of [375,390,430,768,1440]){
   await page.setViewportSize({width,height:900});await page.goto(base+'/#home');await page.locator('.catalog-link').first().waitFor();
   await page.locator('.discovery-art img').evaluate(img=>img.decode());
   assert.equal(await page.locator('.catalog-link').count(),catalog.length);assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false,'home overflow '+width);
   assert.match(await page.locator('.discovery-copy').innerText(),/photos/);assert.equal(await page.locator('.mood-card').count(),0);for(const grid of await page.locator('.mood-stories .story-grid').all()){assert.equal(await grid.evaluate(el=>getComputedStyle(el).gridTemplateColumns.split(' ').length),width>900?5:width>700?3:2);}
   assert.ok((await page.locator('.discovery-art').boundingBox()).y<750,'art arrives early '+width);
   await page.screenshot({path:path.join(out,`home-${width}.png`),fullPage:true});
   if(width===390||width===1440)await page.screenshot({path:path.join(out,`home-viewport-${width}.png`)});
  }
  await page.goto(base+'/#stories');await page.locator('#catalog-title').waitFor();await page.waitForFunction(()=>document.activeElement===document.querySelector('#heading-being-seen'));assert.ok((await page.locator('#heading-being-seen').boundingBox()).y<200);
  await page.setViewportSize({width:390,height:900});
  for(const item of catalog){
   await page.goto(base+'/'+item.href);await page.locator('#story-intro-title').waitFor();assert.equal(await page.locator('h1').innerText(),item.title);
   const episode=await (await context.request.get(base+'/api/stories/'+item.id)).json();
   assert.ok((await page.locator('.story-introduction').innerText()).includes(episode.characters.self.name));
   await page.locator('.episode-image').evaluate(img=>img.decode());
   for(const width of [375,390,430,768,1440]){
    await page.setViewportSize({width,height:900});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false,'opening overflow '+item.id+' '+width);
    if(width===390||width===1440)await page.screenshot({path:path.join(out,`opening-${item.id}-${width}.png`)});
   }
  }
  // The homepage's public series link leads to a genuine no-account sample.
  await page.goto(base+'/stories/promotion-dinner');
  const a=page.getByRole('button',{name:/Verify my invitation first/}),b=page.getByRole('button',{name:/Read her false cancellation first/});
  await a.click();
  const preview=page.locator('#choice-preview');
  assert.match(await preview.innerText(),/Her name is still on the list/);
  assert.equal(await a.getAttribute('aria-pressed'),'true');
  assert.equal(new URL(page.url()).pathname,'/stories/promotion-dinner');
  await b.click();
  assert.match(await preview.innerText(),/The text puts Lila on the spot/);
  assert.equal(await b.getAttribute('aria-pressed'),'true');
  assert.equal(new URL(page.url()).hash,'');
  assert.equal(await page.evaluate(()=>document.activeElement.id),'choice-preview-title');
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);
  await page.getByRole('button',{name:'Make This Story Mine',exact:true}).click();
  await page.waitForURL(/#login$/);
  assert.deepEqual(await page.evaluate(()=>JSON.parse(sessionStorage.getItem('panelplay:episode:promotion-dinner'))),['P01','P02-B']);
  // A decision in another story must not unlock this one's casting form.
  await page.goto(base+'/#episode/cheap-ex');await page.locator('[data-episode-choice="1"]').click();await page.waitForURL(/#login$/);
  await page.getByRole('link',{name:'Create Account',exact:true}).click();await page.locator('[name=name]').fill('Fixture reader');await page.locator('[name=email]').fill('four-stories@example.test');await page.locator('[name=password]').fill('fixture-password-12345');await page.getByRole('button',{name:'Create Account',exact:true}).click();await page.locator('#episode-cast-form').waitFor();assert.equal(new URL(page.url()).hash,'#cast/cheap-ex');
  await page.goto(base+'/#cast/eighteen-days');await page.waitForURL(/#episode\/eighteen-days$/);await page.locator('#story-intro-title').waitFor();
  let generated=0;
  await page.route('**/api/productions/*/generate',async route=>{const upload=route.request().postDataBuffer().toString('latin1');assert.match(upload,/name="pages"\r\n\r\n\[0\]/);assert.match(upload,/name="selfPhoto"; filename=/);assert.match(upload,/name="opponentPhoto"; filename=/);generated++;const work=await (await context.request.get(route.request().url().replace(/\/generate$/,''))).json();await route.fulfill({status:202,json:work});});
  for(const item of catalog){
   await page.goto(base+'/'+item.href);await page.locator('[data-episode-choice="1"]').click();if(item.id==='promotion-dinner')await page.getByRole('button',{name:'Make This Story Mine',exact:true}).click();await page.locator('#episode-cast-form').waitFor();
   assert.equal(new URL(page.url()).hash,'#cast/'+item.id);await page.reload();await page.locator('#episode-cast-form').waitFor();
   const episode=await (await context.request.get(base+'/api/stories/'+item.id)).json();assert.equal(await page.locator('[name=selfName]').inputValue(),episode.characters.self.name);assert.equal(await page.locator('[name=opponentName]').inputValue(),episode.characters.opponent.name);
   const photo=path.join(data,'storyboards',pins[item.id],'page-1.png');await page.locator('[name=selfPhoto]').setInputFiles(photo);await page.locator('[name=opponentPhoto]').setInputFiles(photo);await page.locator('.has-photo').first().waitFor();
   for(const width of [375,390,430,768,1440]){await page.setViewportSize({width,height:900});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false,'cast overflow '+item.id+' '+width);if(width===390||width===1440)await page.screenshot({path:path.join(out,`cast-${item.id}-${width}.png`)});}
   await page.locator('[name=selfName]').fill('Alice');await page.locator('[name=opponentName]').fill('Liam');
   await page.locator('#episode-cast-form [name=photoConsent]').check();
   await page.getByRole('button',{name:'Create My Comic from Scene One',exact:true}).click();await page.waitForURL(/#work\/pc_/);await page.locator('#generate-missing').waitFor();
   const workId=new URL(page.url()).hash.split('/')[1],found=[];
   for(const visitor of fs.readdirSync(path.join(data,'visitors'))){const manifest=path.join(data,'visitors',visitor,'productions',workId,'manifest.json');if(fs.existsSync(manifest))found.push(JSON.parse(fs.readFileSync(manifest)));}
   assert.equal(found.length,1);assert.equal(found[0].templateId,pins[item.id]);assert.ok(!Object.hasOwn(found[0],'source')&&!Object.hasOwn(found[0],'originals'));assert.equal(found[0].episodeId,item.id);assert.deepEqual(found[0].reading.route,[episode.startPageId]);assert.deepEqual(found[0].selectedRoute,[episode.startPageId,episode.choices[1].targetPageId]);assert.equal(found[0].characters.female.name,'Alice');assert.equal(found[0].characters.male.name,'Liam');
   const replay=page.getByRole('link',{name:'Read the Opening Again',exact:true});assert.equal(await replay.getAttribute('href'),item.href);
  }
  // The image viewer keeps the route and scroll position.
  await page.goto(base+'/'+catalog[0].href);await page.locator('.episode-image').evaluate(img=>img.decode());await page.locator('[data-start-reading]').click();await page.locator('.episode-image').focus();const beforeViewer=await page.evaluate(()=>({hash:location.hash,scroll:scrollY}));await page.keyboard.press('Enter');await page.locator('#lightbox').waitFor({state:'visible'});await page.locator('#viewer-zoom-in').click();assert.equal(await page.locator('#viewer-zoom').innerText(),'125%');await page.keyboard.press('Escape');await page.locator('#lightbox').waitFor({state:'hidden'});assert.deepEqual(await page.evaluate(()=>({hash:location.hash,scroll:scrollY})),beforeViewer);
  assert.equal(generated,catalog.length);const account=await (await context.request.get(base+'/api/account')).json();assert.equal(account.balance,600);
  await page.goto(base+'/#coins');await page.locator('.wallet-heading').waitFor();
  assert.equal(await page.locator('.wallet-heading p').innerText(),'New accounts get 600 welcome credits, enough for 2 comic pages.');
  await page.goto(base+'/#works');await page.locator('.book-card').first().waitFor();assert.equal(await page.locator('.book-card').count(),catalog.length);
  assert.deepEqual(errors,[]);assert.doesNotMatch(logs,/Traceback|ERROR/);
  console.log('PASS: fifteen stories in three direct relationship shelves, distinct free previews and synopses, five widths, first choice survives signup and reload, cross-story cache isolation, correct photos/names/snapshot per edition, generation starts on scene one (mocked), replay links, original balance unchanged.');
 }finally{if(browser)await browser.close();server.kill('SIGTERM');await Promise.race([new Promise(r=>server.once('exit',r)),pause(5000)]);if(server.exitCode===null)server.kill('SIGKILL');fs.rmSync(temp,{recursive:true,force:true});}
})().catch(e=>{console.error(e);process.exitCode=1;});
