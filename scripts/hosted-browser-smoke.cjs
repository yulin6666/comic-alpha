/* Runs the real Gunicorn entry point with isolated fixtures; never calls a model. */
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs'),path=require('node:path'),os=require('node:os'),net=require('node:net');
const {spawn,spawnSync}=require('node:child_process');
const assert=require('node:assert/strict'),crypto=require('node:crypto');
const ROOT=path.resolve(__dirname,'..'),PLAYER=path.join(ROOT,'player');
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
(async()=>{
 const temp=fs.mkdtempSync(path.join(os.tmpdir(),'panelplay-hosted-'));
 const bundle=path.join(temp,'fixture.zip'),author=path.join(temp,'author'),host=path.join(temp,'host');
 const fixture=String.raw`import sys,json,io
from pathlib import Path
sys.path.insert(0,'backend')
from PIL import Image
import storage,episode_bundle
root=storage.folder('storyboards','sb_'+'f'*24);root.mkdir(parents=True)
ids=['P01','P02-A','P02-B']
book={'id':root.name,'title':'My Cheap Ex Is About to Pay','createdAt':storage.now(),'pages':[{'title':p,'rows':[{'height':180,'panels':[{'text':'Fixture comic'}]}]} for p in ids],'originals':{str(i):f'page-{i+1}.png' for i in range(3)},'routePageCount':2,'interaction':{'version':1,'startPageId':'P01','pageIds':ids,'nodes':{'P01':{'ending':False,'choices':[{'id':'A','text':'当面问清楚','targetPageId':'P02-A'},{'id':'B','text':'拨通她的电话','targetPageId':'P02-B'}]},'P02-A':{'ending':True,'choices':[]},'P02-B':{'ending':True,'choices':[]}}}}
for name in book['originals'].values():Image.new('RGB',(120,180),'navy').save(root/name)
storage.atomic_json(root/'storyboard.json',book)
episode_bundle.export_bundle(book,sys.argv[1])`;
 const prep=spawnSync(path.join(PLAYER,'.venv/bin/python'),['-c',fixture,bundle],{cwd:PLAYER,env:{...process.env,PANELPLAY_MODE:'local',PANELPLAY_DATA_DIR:author},encoding:'utf8'});
 assert.equal(prep.status,0,prep.stderr);
 const probe=net.createServer();await new Promise(resolve=>probe.listen(0,'127.0.0.1',resolve));const port=probe.address().port;await new Promise(resolve=>probe.close(resolve));
 const base=`http://localhost:${port}`,access='qa-'+crypto.randomUUID(),admin='admin-'+crypto.randomUUID();
 let logs='',server,browser;
 const image=process.env.PANELPLAY_TEST_CONTAINER,container='panelplay-qa-'+crypto.randomBytes(6).toString('hex');
 try{
  const cloudEnv={PANELPLAY_MODE:'hosted',PANELPLAY_DATA_DIR:image?'/data':host,PORT:image?'8080':String(port),PANELPLAY_PUBLIC_URL:base,
   PANELPLAY_SESSION_SECRET:crypto.randomBytes(32).toString('hex'),PANELPLAY_ACCESS_PASSWORD:access,
   GOOGLE_CLIENT_ID:'qa.apps.googleusercontent.com',GOOGLE_CLIENT_SECRET:'qa-not-a-real-google-secret',
   PANELPLAY_ADMIN_PASSWORD:admin,OPENAI_API_KEY:'test-not-a-real-api-key',PANELPLAY_WELCOME_CREDITS:'1500'};
  if(image){
   fs.mkdirSync(host,{recursive:true});
   const args=['run','--rm','--name',container,'-p',`127.0.0.1:${port}:8080`,'-v',`${host}:/data`];
   for(const [key,value] of Object.entries(cloudEnv))args.push('-e',`${key}=${value}`);
   args.push(image);server=spawn('docker',args,{stdio:['ignore','pipe','pipe']});
  }else server=spawn(path.join(PLAYER,'.venv/bin/gunicorn'),['--config','gunicorn.conf.py','wsgi:application'],{cwd:PLAYER,env:{...process.env,...cloudEnv},stdio:['ignore','pipe','pipe']});
  server.stdout.on('data',x=>logs+=x);server.stderr.on('data',x=>logs+=x);
  let ready=false;
  for(let i=0;i<100;i++){try{if((await fetch(base+'/api/health')).ok){ready=true;break;}}catch{}if(server.exitCode!==null)break;await pause(100);}
  assert.ok(ready,logs);
  browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_PATH||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
  const owner=await browser.newContext({viewport:{width:1440,height:1000}}),a=await browser.newContext({viewport:{width:390,height:844}}),b=await browser.newContext();
  const management=await owner.newPage();await management.goto(base+'/admin');
  await management.locator('[name=password]').fill(admin);await management.getByRole('button',{name:'Open Admin',exact:true}).click();await management.waitForURL(base+'/admin');
  await management.locator('[name=bundle]').setInputFiles(bundle);await Promise.all([management.waitForResponse(r=>r.url().endsWith('/admin/import')),management.getByRole('button',{name:'Import Story',exact:true}).click()]);
  await management.getByText('Imported: My Cheap Ex Is About to Pay · 3 pages',{exact:true}).waitFor();
  await management.getByRole('heading',{name:'Home catalog · 1 of 15 published'}).waitFor();
  await management.getByRole('heading',{name:'Missing (14)'}).waitFor();
  assert.equal(await management.getByRole('link',{name:'My Cheap Ex Is About to Pay'}).getAttribute('href'),'/#episode/cheap-ex');
  const report=await b.newPage();
  await report.goto(base+'/static/privacy.html');
  await report.locator('[name=email]').fill('reporter@example.test');
  await report.locator('[name=details]').fill('Fixture: I did not approve this likeness.');
  const [received]=await Promise.all([report.waitForResponse(r=>r.url().endsWith('/api/privacy/report')),report.getByRole('button',{name:'Send Report'}).click()]);
  assert.equal(received.status(),201);
  await report.getByText(/Report received. Your reference:/).waitFor();
  await management.reload();
  await management.locator('details summary').filter({hasText:await report.locator('#privacy-report-status').innerText().then(t=>t.split(': ').at(-1))}).click();
  await management.getByText('Fixture: I did not approve this likeness.').waitFor();
  await management.getByRole('button',{name:'Mark Report Reviewed'}).click();
  await management.getByRole('heading',{name:/Pending privacy reports/}).waitFor({state:'detached'});
  await report.close();
  const page=await a.newPage(),errors=[];page.on('pageerror',error=>errors.push(error.message));
  await page.goto(base+'/#login');await page.locator('#google-login').waitFor();
  assert.equal(await page.locator('#google-login').isEnabled(),true);
  const out=path.join(ROOT,'.runtime/google-ui');fs.mkdirSync(out,{recursive:true});
  for(const width of [375,390,430,768,1440]){await page.setViewportSize({width,height:900});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false,'login overflow '+width);await page.screenshot({path:path.join(out,'login-'+width+'.png'),fullPage:false});}
  await page.setViewportSize({width:390,height:844});
  await page.route('https://accounts.google.com/**',route=>route.fulfill({contentType:'text/html',body:'<h1>Google sign-in fixture</h1>'}));
  await page.locator('#google-login').click();await page.waitForURL('https://accounts.google.com/**');
  const googleURL=new URL(page.url());assert.equal(googleURL.searchParams.get('code_challenge_method'),'S256');assert.ok(googleURL.searchParams.get('nonce'));assert.ok(!googleURL.searchParams.has('client_secret'));
  await page.goto(base);
  await page.locator('.catalog-story').first().waitFor();assert.equal(await page.locator('.catalog-story').count(),1);
  const config=await (await a.request.get(base+'/api/config')).json();assert.equal(config.generationReady,true);assert.equal(config.authenticated,false);assert.equal(config.hosted,true);assert.ok(config.csrfToken);assert.ok(!JSON.stringify(config).includes('test-not-a-real-api-key'));
  await page.locator('.catalog-link').first().click();await page.locator('.episode-image').waitFor();await page.locator('[data-episode-choice="1"]').click();
  await page.waitForURL(/#login$/);await page.getByRole('link',{name:'Create Account',exact:true}).click();
  await page.locator('#auth-form [name=name]').fill('QA reader');await page.locator('#auth-form [name=email]').fill('qa-reader@example.test');await page.locator('#auth-form [name=password]').fill('qa-password-12345');
  await page.getByRole('button',{name:'Create Account',exact:true}).click();await page.locator('#episode-cast-form').waitFor();
  const fixturePhoto=path.join(author,'storyboards','sb_'+'f'.repeat(24),'page-1.png');
  await page.locator('[name=selfPhoto]').setInputFiles(fixturePhoto);await page.locator('[name=opponentPhoto]').setInputFiles(fixturePhoto);
  await page.locator('#episode-cast-form [name=photoConsent]').check();
  let work;
  await page.route('**/api/productions/*/generate',async route=>{const upload=route.request().postDataBuffer().toString('latin1');assert.match(upload,/name="pages"\r\n\r\n\[0\]/);assert.match(upload,/name="selfPhoto"; filename=/);assert.match(upload,/name="opponentPhoto"; filename=/);const response=await a.request.get(route.request().url().replace(/\/generate$/,''));work=await response.json();await route.fulfill({status:202,json:work});});
  await Promise.all([page.waitForResponse(r=>r.url().endsWith('/generate')),page.getByRole('button',{name:'Create My Comic from Scene One',exact:true}).click()]);
  await page.waitForURL(/#work\/pc_/);await page.locator('#generate-missing').waitFor();assert.equal(work.creditMode,'hosted-beta');assert.deepEqual(work.reading.route,['P01']);
  const ownerSpace=(await (await a.request.get(base+'/api/account')).json()).spaceId;
  const privateComic=path.join(host,'visitors',ownerSpace,'productions',work.id);
  const savedComic=JSON.parse(fs.readFileSync(path.join(privateComic,'manifest.json')));
  assert.match(savedComic.templateId,/^sb_[a-f0-9]{24}$/);
  assert.ok(!Object.hasOwn(savedComic,'source')&&!Object.hasOwn(savedComic,'originals'));
  assert.deepEqual(fs.readdirSync(privateComic).sort(),['manifest.json']);
  assert.deepEqual(work.originalUrls,{});assert.ok(!Object.hasOwn(work,'templateId'));

  assert.equal(await page.locator('[data-setting]').count(),0);assert.equal(await page.locator('[data-reader-choice]').count(),0);
  await page.reload();await page.locator('#work-photos [name=selfPhoto]').waitFor();
  assert.equal(await page.locator('#work-photos [name=photoConsent]').isChecked(),false);
  const outsider=await b.newPage();await outsider.goto(base+'/#signup');await outsider.locator('#auth-form [name=name]').fill('Other reader');await outsider.locator('#auth-form [name=email]').fill('other@example.test');await outsider.locator('#auth-form [name=password]').fill('other-password-12345');await outsider.getByRole('button',{name:'Create Account',exact:true}).click();await outsider.locator('.empty').waitFor();
  assert.equal((await b.request.get(base+'/api/productions/'+work.id+'/files/female.png')).status(),404);assert.equal((await b.request.get(base+'/api/productions/'+work.id)).status(),404);
  assert.deepEqual((await (await b.request.get(base+'/api/productions')).json()).items,[]);
  await page.goto(base+'/#coins');await page.getByRole('heading',{name:'Fuel your next comeback.',exact:true}).waitFor();assert.equal(await page.locator('[data-pack]').count(),0);
  await page.goto(base+'/#profile');await page.getByRole('heading',{name:'Your Story. Your Space.',exact:true}).waitFor();assert.equal(await page.locator('[data-setting]').count(),0);
  await page.locator('#account-feedback-form [name=category]').selectOption('comic');
  await page.locator('#account-feedback-form [name=details]').fill('Fixture: feedback from the account page.');
  const [feedbackResponse]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/feedback')),page.getByRole('button',{name:'Send Feedback',exact:true}).click()]);
  assert.equal(feedbackResponse.status(),201);
  await page.getByText('Feedback sent. Thanks for letting us know.',{exact:true}).waitFor();
  assert.equal((await b.request.get(base+'/admin/feedback',{maxRedirects:0})).status(),302);
  await management.goto(base+'/admin/feedback');
  await management.getByText('漫画或生成',{exact:true}).click();
  await management.getByText('Fixture: feedback from the account page.',{exact:true}).waitFor();
  await management.getByRole('button',{name:'标记已处理',exact:true}).click();
  await management.getByRole('link',{name:'已处理',exact:true}).click();
  await management.getByText('漫画或生成',{exact:true}).waitFor();
  await management.goto(base+'/admin');
  await page.locator('#connect-google-form [name=currentPassword]').fill('qa-password-12345');
  await page.locator('#connect-google').click();await page.waitForURL('https://accounts.google.com/**');
  await page.goto(base+'/#profile');await page.locator('#profile-form').waitFor();
  await page.locator('#profile-form [name=name]').fill('QA visitor');await page.locator('#profile-form button').click();await page.getByText('Display name saved.',{exact:true}).waitFor();
  await management.reload();const row=management.locator('tr').filter({hasText:'QA visitor'});await row.locator('[name=amount]').fill('600');await Promise.all([management.waitForResponse(r=>r.url().endsWith('/admin/credits')),row.getByRole('button',{name:'Add Credits',exact:true}).click()]);
  assert.equal((await (await a.request.get(base+'/api/account')).json()).balance,2100);
  for(const hash of ['#home','#episode','#cast','#works','#profile','#coins']){await page.goto(base+'/'+hash);await page.locator('.loading').waitFor({state:'detached'});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false,hash+' overflow');assert.equal(await page.locator('html').getAttribute('lang'),'en');assert.doesNotMatch(await page.locator('body').innerText(),/[\u4e00-\u9fff]/);assert.doesNotMatch(await page.locator('body').innerText(),/Studio|分镜/);}
  await page.goto(base+'/#profile');await page.locator('#create-recovery-key').waitFor();
  const [recoveryDownload]=await Promise.all([page.waitForEvent('download'),page.locator('#create-recovery-key').click()]);
  assert.equal(recoveryDownload.suggestedFilename(),'panelplay-recovery-key.txt');
  const recoveryKey=await page.locator('#recovery-key-value').inputValue();assert.match(recoveryKey,/^[a-f0-9]{32}\.[A-Za-z0-9_-]{43}$/);
  await outsider.goto(base+'/#profile');await outsider.locator('#restore-workspace-form [name=recoveryKey]').fill(recoveryKey);
  await Promise.all([outsider.waitForResponse(r=>r.url().endsWith('/api/account/restore')),outsider.getByRole('button',{name:'Restore My Workspace',exact:true}).click()]);
  await outsider.waitForFunction(()=>document.querySelector('#nav-name')?.textContent==='QA visitor');
  assert.equal((await (await b.request.get(base+'/api/account')).json()).balance,2100);
  assert.equal((await b.request.get(base+'/api/productions/'+work.id)).status(),200);
  if(image){
   const restarted=spawnSync('docker',['restart',container],{encoding:'utf8'});assert.equal(restarted.status,0,restarted.stderr);
   let recovered=false;for(let i=0;i<100;i++){try{if((await fetch(base+'/api/health')).ok){recovered=true;break;}}catch{}await pause(100);}assert.ok(recovered,'Container restart failed');
   const retained=await (await a.request.get(base+'/api/account')).json();assert.equal(retained.name,'QA visitor');assert.equal(retained.balance,2100);
   const inspection=spawnSync('docker',['exec',container,'sh','-c','test ! -e /app/studio && test ! -e /app/player/.env && test ! -e /app/data'],{encoding:'utf8'});assert.equal(inspection.status,0,inspection.stderr);
  }
  // The avatar menu mirrors the compact reference: identity, three actions,
  // and the balance outside the dropdown. Account is not a navigation entry.
  const navOut=path.join(ROOT,'.runtime/nav-ui');fs.mkdirSync(navOut,{recursive:true});
  for(const width of [375,390,430,768,1440]){
   await page.setViewportSize({width,height:900});await page.goto(base+'/#coins');await page.locator('#wallet-balance').waitFor();
   await page.locator('.account-menu summary').click();
   assert.equal(await page.locator('#nav-email').innerText(),'qa-reader@example.test');
   assert.equal(await page.locator('.account-menu-items > *').count(),3);
   assert.deepEqual(await page.locator('.account-menu-items > *').allInnerTexts(),['My Comics','Credits & history','Log out']);
   assert.equal(await page.locator('header a[href="#profile"],footer a[href="#profile"]').count(),0);
   assert.equal(await page.locator('.account-dropdown #nav-balance').count(),0);
   assert.equal(await page.locator('#nav-balance').innerText(),'2,100');
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false,'header overflow '+width);
   const bounds=await page.locator('.account-dropdown').boundingBox();assert.ok(bounds.x>=0&&bounds.x+bounds.width<=width,'dropdown viewport '+width);
   await page.screenshot({path:path.join(navOut,'menu-'+width+'.png'),fullPage:false});
   await page.keyboard.press('Escape');assert.equal(await page.locator('.account-menu').getAttribute('open'),null);
   assert.equal(await page.locator('.account-menu summary').evaluate(el=>document.activeElement===el),true);
   await page.keyboard.press('Enter');await page.locator('.account-dropdown a[href="#works"]').click();await page.waitForURL(/#works$/);await page.locator('.book-card').waitFor();
   assert.equal(await page.locator('.account-menu').getAttribute('open'),null);
   await page.locator('.account-menu summary').click();await page.mouse.click(4,400);assert.equal(await page.locator('.account-menu').getAttribute('open'),null);
  }
  // Exercise real logout and email/password login, preserving comics and balance.
  await page.goto(base+'/#home');await page.locator('.account-menu summary').click();await page.locator('#logout').click();
  await page.locator('#sign-in-link').waitFor();assert.equal((await a.request.get(base+'/api/account')).status(),401);
  await page.goto(base+'/#works');await page.locator('#auth-form').waitFor();
  await page.locator('[name=email]').fill('qa-reader@example.test');await page.getByRole('button',{name:'Continue with email',exact:true}).click();await page.locator('[name=password]').fill('qa-password-12345');await page.getByRole('button',{name:'Sign In',exact:true}).click();await page.locator('.book-card').waitFor();
  assert.equal((await (await a.request.get(base+'/api/account')).json()).balance,2100);
  const accountOut=path.join(ROOT,'.runtime/account-ui');fs.mkdirSync(accountOut,{recursive:true});
  for(const width of [375,390,430,768,1440]){
   await page.setViewportSize({width,height:900});
   for(const hash of ['#home','#episode','#profile','#works']){await page.goto(base+'/'+hash);await page.locator('.loading').waitFor({state:'detached'});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false,hash+' overflow '+width);}
   await page.screenshot({path:path.join(accountOut,'works-'+width+'.png'),fullPage:false});
   await page.goto(base+'/#profile');await page.locator('#password-form').waitFor();await page.screenshot({path:path.join(accountOut,'account-'+width+'.png'),fullPage:false});
  }
  assert.deepEqual(errors,[]);assert.doesNotMatch(logs,/Traceback|ERROR/);
  console.log(`PASS: ${image?'Docker container + persistent volume restart':'real Gunicorn startup'}, admin login/import/credit grant, Google sign-in SDK redirect, email/password signup/login/logout, mobile photo casting from opening, CSRF upload, five responsive widths, no browser key fields or free claims, private visitor files/workspaces, recovery-key download/restore with retained balance, no browser or server errors; no model calls.`);
 }finally{
  if(browser)await browser.close();
  if(image)spawnSync('docker',['rm','-f',container],{stdio:'ignore'});
  if(server&&server.exitCode===null){server.kill('SIGTERM');await Promise.race([new Promise(resolve=>server.once('exit',resolve)),pause(5000)]);if(server.exitCode===null)server.kill('SIGKILL');}
  fs.rmSync(temp,{recursive:true,force:true});
 }
})().catch(error=>{console.error(error);process.exitCode=1;});
