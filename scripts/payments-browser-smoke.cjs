/* Stripe UI acceptance with intercepted provider/API responses; never creates a payment. */
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const ROOT=path.resolve(__dirname,'..'),BASE='http://localhost:8101',OUT=path.join(ROOT,'.runtime/stripe-ui');
(async()=>{
 fs.mkdirSync(OUT,{recursive:true});
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_PATH||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',args:['--disable-gpu']});
 const context=await browser.newContext({viewport:{width:1440,height:1000}}),page=await context.newPage(),errors=[];
 page.on('pageerror',error=>errors.push(error.message));
 try{
  const accountFixture={name:'QA reader',balance:1500,history:[],hasRecoveryKey:false,spaceId:'fixture'};
  await page.route('**/api/config',route=>route.fulfill({json:{authenticated:true,user:{email:'qa@example.test'},csrfToken:'fixture',hosted:false,generationReady:true}}));
  await page.route('**/api/account',route=>route.fulfill({json:accountFixture}));
  const initialConfig=await (await context.request.get(BASE+'/api/payments/config')).json();
  await page.route('**/api/payments/config',route=>route.fulfill({json:{...initialConfig,enabled:false,mode:'disabled'}}));
  await page.goto(BASE+'/#coins');await page.locator('[data-buy-pack]').first().waitFor();
  assert.deepEqual(await page.locator('[data-buy-pack]').allInnerTexts(),['Buy for $4.99','Buy for $9.99','Buy for $19.99']);
  assert.equal(await page.locator('[data-buy-pack]:disabled').count(),3);
  for(const width of [375,390,430,768,1440]){
   await page.setViewportSize({width,height:900});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false,'wallet overflow '+width);
  }
  await page.setViewportSize({width:1440,height:1000});await page.screenshot({path:path.join(OUT,'wallet-desktop.png'),fullPage:false});
  await page.locator('.pack-grid').screenshot({path:path.join(OUT,'packs-desktop.png')});
  await page.setViewportSize({width:390,height:844});await page.evaluate(()=>scrollTo(0,0));await page.screenshot({path:path.join(OUT,'wallet-mobile.png'),fullPage:false});
  await page.locator('.pack-grid').screenshot({path:path.join(OUT,'packs-mobile.png')});
  const account=accountFixture,config=await (await context.request.get(BASE+'/api/payments/config')).json();
  let balance=1500,calls=0,syncs=0;const requestIds=[],id='a'.repeat(32);
  await page.route('**/api/account',route=>route.fulfill({json:{...account,balance}}));
  await page.route('**/api/payments/config',route=>route.fulfill({json:{...config,mode:'test',enabled:true}}));
  await page.route('**/api/payments/checkout',async route=>{
   const body=route.request().postDataJSON();assert.deepEqual(Object.keys(body).sort(),['pack','requestId']);assert.equal(body.pack,'starter');requestIds.push(body.requestId);
   if(++calls===1)return route.fulfill({status:503,json:{error:'Stripe connection interrupted. Please retry.'}});
   await route.fulfill({json:{orderId:id,url:'https://checkout.stripe.com/c/pay/panelplay-browser-fixture'}});
  });
  await page.route('https://checkout.stripe.com/**',route=>route.fulfill({contentType:'text/html',body:'<h1>Intercepted Checkout fixture</h1>'}));
  await page.reload();await page.getByRole('button',{name:'Buy for $4.99',exact:true}).waitFor();
  await page.getByRole('button',{name:'Buy for $4.99',exact:true}).click();await page.getByText('Checkout could not open',{exact:true}).waitFor();
  await page.getByRole('button',{name:'Retry Secure Checkout',exact:true}).click();await page.waitForURL('https://checkout.stripe.com/**');
  assert.equal(requestIds.length,2);assert.equal(requestIds[0],requestIds[1]);
  await page.route('**/api/payments/orders/*/sync',route=>{
   syncs++;if(syncs>=2)balance=4500;
   return route.fulfill({json:{id,pack:'starter',mode:'test',status:syncs<2?'pending':'paid',credits:3000,credited:syncs<2?0:3000,amount:499,currency:'usd'}});
  });
  await page.goto(BASE+'/?checkout=success&order='+id+'#coins');
  await page.getByText('Your credits are ready',{exact:true}).waitFor();assert.equal(await page.locator('#wallet-balance').innerText(),'4,500');
  assert.equal(new URL(page.url()).search,'');assert.ok(syncs>=2);
  balance=1500;await page.route('**/api/payments/orders/*',route=>route.fulfill({json:{id,pack:'starter',mode:'test',status:'open'}}));
  await page.goto(BASE+'/?checkout=canceled&order='+id+'#coins');await page.getByText('Checkout closed',{exact:true}).waitFor();
  assert.equal(await page.locator('#wallet-balance').innerText(),'1,500');
  await page.unroute('**/api/payments/orders/*/sync');await page.route('**/api/payments/orders/*/sync',route=>route.fulfill({status:404,json:{error:'Purchase not found.'}}));
  await page.goto(BASE+'/?checkout=success&order='+'b'.repeat(32)+'#coins');await page.getByText('Unable to confirm payment',{exact:true}).waitFor();
  assert.equal(await page.locator('#wallet-balance').innerText(),'1,500');assert.deepEqual(errors,[]);
  console.log('PASS Stripe UI: exact prices, disabled configuration, five viewports, checkout retry reuses request ID, intercepted Stripe redirect, pending/confirmed/canceled/forged return states. No Stripe or model API calls; no real ledger changes.');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
