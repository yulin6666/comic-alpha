/* Real local browser + Gunicorn with isolated state and mocked email only. */
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),os=require('node:os'),net=require('node:net');
const {spawn}=require('node:child_process');
(async()=>{
 const player=path.resolve(__dirname,'../player'),temp=fs.mkdtempSync(path.join(os.tmpdir(),'comic-email-gate-'));
 const probe=net.createServer();await new Promise(r=>probe.listen(0,'127.0.0.1',r));const port=probe.address().port;await new Promise(r=>probe.close(r));
 const base='http://localhost:'+port;
 fs.writeFileSync(path.join(temp,'gate_fixture.py'),
  'import email_verification\nemail_verification._deliver = lambda addr, code, nonce: True\nemail_verification.secrets.randbelow = lambda limit: 82941\nfrom wsgi import application\n');
 const env={...process.env,PYTHONPATH:[temp,path.join(player,'backend')].join(path.delimiter),
  PANELPLAY_MODE:'hosted',PANELPLAY_DATA_DIR:temp,PORT:String(port),PANELPLAY_PUBLIC_URL:base,
  PANELPLAY_SESSION_SECRET:'s'.repeat(40),PANELPLAY_ADMIN_PASSWORD:'isolated-admin-password',
  OPENAI_API_KEY:'fixture-not-used',PANELPLAY_EMAIL_VERIFICATION:'required',
  RESEND_API_KEY:'fixture-not-used',PANELPLAY_EMAIL_FROM:'verify@example.test'};
 const server=spawn(path.join(player,'.venv/bin/gunicorn'),['--config','gunicorn.conf.py','gate_fixture:application'],{cwd:player,env});
 let browser;
 try{
  let ready=false;for(let i=0;i<110;i++){try{if((await fetch(base+'/api/health')).ok){ready=true;break;}}catch{}await new Promise(r=>setTimeout(r,60));}
  assert.ok(ready,'Local app unavailable');
  browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_PATH||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
  const ctx=await browser.newContext({viewport:{width:390,height:844}}),tab=await ctx.newPage();
  await tab.goto(base+'/#signup');
  await tab.locator('#auth-form [name=name]').fill('Fixture reader');
  await tab.locator('#auth-form [name=email]').fill('fixture-gate@example.test');
  await tab.locator('#auth-form [name=password]').fill('fixture-password-123');
  const [sent]=await Promise.all([tab.waitForResponse(r=>r.url().endsWith('/api/auth/email/send')),
     tab.getByRole('button',{name:'Create Account',exact:true}).click()]);
  assert.equal(sent.status(),200);await tab.waitForURL(/#verify$/);
  await tab.getByRole('heading',{name:'Verify your email',exact:true}).waitFor();
  assert.equal(await tab.locator('#nav-credit-link').isVisible(),false);
  assert.equal(await tab.locator('.account-menu').isVisible(),false);
  for(const hash of ['#works','#profile','#coins','#work/pc_ignored','#login']){
   await tab.goto(base+'/'+hash);await tab.waitForURL(/#verify$/);
   await tab.getByRole('heading',{name:'Verify your email',exact:true}).waitFor();
   assert.equal(await tab.getByText('You can still read and view your history.').count(),0);
  }
  await tab.goto(base+'/#home');await tab.getByRole('heading',{name:/This time/}).waitFor();
  assert.equal((await ctx.request.get(base+'/api/account')).status(),403);
  await tab.goto(base+'/#works');await tab.waitForURL(/#verify$/);
  await tab.locator('[name=code]').fill('082941');await tab.getByRole('button',{name:'Verify Email',exact:true}).click();
  await tab.waitForURL(/#works$/);await tab.getByRole('heading',{name:'Your Comics. Your Comebacks.'}).waitFor();
  assert.equal(await tab.locator('#nav-credit-link').isVisible(),true);
  assert.equal((await ctx.request.get(base+'/api/account')).status(),200);
  console.log('PASS: signup verification, private-link interception, public home, hidden pending account nav, verification then original route.');
 }finally{if(browser)await browser.close();server.kill();fs.rmSync(temp,{recursive:true,force:true});}
})().catch(e=>{console.error(e);process.exitCode=1;});
