const E=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const $=(s,r=document)=>r.querySelector(s);
const money=pack=>new Intl.NumberFormat('en-US',{style:'currency',currency:pack.currency.toUpperCase()}).format(pack.amount/100);
const number=value=>value.toLocaleString('en-US');
const attemptKey=(mode,pack)=>`panelplay:checkout:${mode}:${pack}`;
const historyHTML=account=>account.history.map(row=>`<tr><td>${E(row.label)}</td><td>${new Date(row.createdAt).toLocaleString('en-US')}</td><td class="${row.amount>0?'credit-positive':''}">${row.amount>0?'+':''}${number(row.amount)}</td></tr>`).join('');

export async function walletView({main,api,state,token,notify,refreshAccount}){
 const [account,config]=await Promise.all([api('/account'),api('/payments/config')]);if(token!==state.route)return;await refreshAccount(account);
 const freePages=Math.floor(config.welcomeCredits/config.pagePrice);
 const welcome=config.welcomeCredits?`New accounts get ${number(config.welcomeCredits)} welcome credits${freePages?`, enough for ${number(freePages)} comic page${freePages===1?'':'s'}`:''}.`:'Buy credits when you are ready to draw.';
 main.innerHTML=`<div class="wallet-heading"><span class="eyebrow">YOUR CREATIVE FUEL</span><h1>Fuel your next comeback.</h1><p>${E(welcome)}</p><a class="btn" href="#profile">Account &amp; Feedback</a></div><section class="balance-panel"><div><span class="eyebrow">Your Credits</span><strong id="wallet-balance">${number(account.balance)}</strong><p>${number(config.pagePrice)} credits per comic page · Every choice is yours</p></div><div class="coin-art" aria-hidden="true">★</div></section><section class="status-box payment-feedback" id="payment-feedback" role="status" aria-live="polite" hidden></section><div class="section-heading"><div><h2>Keep the Story Going</h2><p>One-time credit packs. No subscription.</p></div>${config.mode==='test'?'<span class="pill neutral">STRIPE TEST MODE</span>':''}</div><section class="pack-grid">${config.packs.map((pack,index)=>`<article class="pack ${index===1?'featured':''}">${index===1?'<span class="pill">POPULAR</span>':''}<h3>${E(pack.title)}</h3><strong>${number(pack.credits)}</strong><p>${pack.credits/config.pagePrice} comic pages</p><button class="btn ${index===1?'primary':'white'} wide" data-buy-pack="${E(pack.id)}" ${config.enabled?'':'disabled'}>Buy for ${money(pack)}</button></article>`).join('')}</section><p class="input-note">${config.enabled?(config.mode==='test'?'Stripe test mode is active. No real money is charged.':'Secure checkout with Stripe. Your card details are handled by Stripe.'):'Checkout is being configured. Purchases are not available yet.'}</p><p class="input-note">Your purchases belong to your account.</p><p class="input-note">Credits are reserved when drawing starts. Unfinished pages are refunded automatically.</p><section class="history-section"><h2>Every Credit, Accounted For</h2><div class="table-scroll"><table><thead><tr><th>Activity</th><th>Date</th><th>Credits</th></tr></thead><tbody id="credit-history">${historyHTML(account)}</tbody></table></div></section>`;
 const checkoutAttempts=new Map();
 const feedback=$('#payment-feedback');
 const show=(title,message,error=false)=>{feedback.hidden=false;feedback.classList.toggle('error',error);feedback.innerHTML=`<strong>${E(title)}</strong><p>${E(message)}</p>`;};
 main.querySelectorAll('[data-buy-pack]').forEach(button=>button.onclick=async()=>{
  const pack=button.dataset.buyPack,key=attemptKey(config.mode,pack);let requestId;
  try{requestId=checkoutAttempts.get(pack)||sessionStorage.getItem(key)||crypto.randomUUID();sessionStorage.setItem(key,requestId);}catch{requestId=checkoutAttempts.get(pack)||crypto.randomUUID();}checkoutAttempts.set(pack,requestId);
  button.disabled=true;button.setAttribute('aria-busy','true');button.textContent='Opening secure checkout…';
  try{
   const result=await api('/payments/checkout',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pack,requestId})});
   if(token!==state.route)return;
   const target=new URL(result.url,location.origin);
   if(!((target.protocol==='https:'&&target.hostname==='checkout.stripe.com')||target.origin===location.origin))throw new Error('Unable to open secure checkout.');
   location.assign(target.href);
  }catch(error){if(token===state.route){show('Checkout could not open',error.message,true);button.disabled=false;button.removeAttribute('aria-busy');button.textContent='Retry Secure Checkout';}}
 });
 const params=new URLSearchParams(location.search),returned=params.get('checkout'),identity=params.get('order');
 if(!returned||!identity||!/^[a-f0-9]{32}$/.test(identity))return;
 const clearAttempt=order=>{try{sessionStorage.removeItem(attemptKey(order.mode,order.pack));}catch{}};
 if(returned==='canceled'){
  try{clearAttempt(await api('/payments/orders/'+identity));}catch{}
  show('Checkout closed','You can choose a credit pack whenever you are ready.');history.replaceState(null,'',location.pathname+'#coins');return;
 }
 if(returned!=='success')return;
 let attempts=0;
 const reconcile=async()=>{
  if(token!==state.route)return;
  show('Confirming your payment','We are checking Stripe before adding your credits.');
  try{
   const order=await api(`/payments/orders/${identity}/sync`,{method:'POST'});if(token!==state.route)return;
   if(['paid','partially_refunded','refunded','disputed'].includes(order.status)){
    clearAttempt(order);const updated=await api('/account');if(token!==state.route)return;
    $('#wallet-balance').textContent=number(updated.balance);$('#credit-history').innerHTML=historyHTML(updated);await refreshAccount(updated);
    show(order.status==='paid'?'Your credits are ready':'Payment updated',order.status==='paid'?`${number(order.credited)} credits have been added to your workspace.`:order.status==='disputed'?'This purchase is on hold while its payment dispute is reviewed.':'Your balance reflects the refund for this purchase.',order.status==='disputed');
    history.replaceState(null,'',location.pathname+'#coins');
   }else if(order.status==='expired'){clearAttempt(order);show('Checkout expired','Choose a pack to start a new checkout.');}
   else if(++attempts<10)state.timer=setTimeout(reconcile,2000);
   else{show('Payment is still being confirmed','Credits appear after Stripe confirms payment. You can return later or check again.');addRetry();}
  }catch(error){if(token===state.route){show('Unable to confirm payment',error.message,true);addRetry();}}
 };
 const addRetry=()=>{const button=document.createElement('button');button.className='btn';button.textContent='Check Payment Again';button.onclick=()=>{attempts=0;reconcile();};feedback.append(button);};
 await reconcile();
}

export function setupRecoveryPanel(panel,{api,account}){
 panel.innerHTML=`<h2>Your Comic Workspace</h2><p>Keep your comics and credits with you. A recovery key restores this workspace in another browser.</p><p class="hint">Sign in with your email and password on another browser, or save a recovery key as a backup.</p><button class="btn" id="create-recovery-key">${account.hasRecoveryKey?'Replace Recovery Key':'Save Recovery Key'}</button><p class="input-note">Keep the key private. Creating a new key replaces the previous one.</p><div id="recovery-key-result" hidden><label class="field">Your recovery key<textarea id="recovery-key-value" readonly rows="4" spellcheck="false"></textarea></label><p class="input-note">The key has also been downloaded. Store it somewhere safe.</p></div><form id="restore-workspace-form"><label class="field">Restore an existing workspace<input name="recoveryKey" type="password" autocomplete="off" placeholder="Paste your recovery key" required></label><button class="btn" type="submit">Restore My Workspace</button></form><p class="error-inline" id="recovery-error" role="alert" hidden></p>`;
 if(account.deletionRequest){
  const section=document.createElement('section');
  section.className='panel';section.id='account-deletion';
  panel.after(section);
  deletionPanel(section,api,account.deletionRequest);
 }
 const error=$('#recovery-error');
 $('#create-recovery-key').onclick=async event=>{
  const button=event.currentTarget;button.disabled=true;error.hidden=true;
  try{
   const result=await api('/account/recovery-key',{method:'POST'});
   $('#recovery-key-value').value=result.recoveryKey;$('#recovery-key-result').hidden=false;button.textContent='Replace Recovery Key';
   const url=URL.createObjectURL(new Blob([`PanelPlay workspace recovery key\nSite: ${location.origin}\n\n${result.recoveryKey}\n\nKeep this key private. Open Profile > Restore My Workspace to restore access.\n`],{type:'text/plain'}));
   const link=document.createElement('a');link.href=url;link.download='panelplay-recovery-key.txt';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }catch(err){error.textContent=err.message;error.hidden=false;}finally{button.disabled=false;}
 };
 $('#restore-workspace-form').onsubmit=async event=>{
  event.preventDefault();const button=event.currentTarget.querySelector('button');button.disabled=true;error.hidden=true;
  try{const result=await api('/account/restore',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({recoveryKey:event.currentTarget.elements.recoveryKey.value.trim()})});history.replaceState(null,'',result.needsAccount?'/#signup':'/#profile');location.reload();}
  catch(err){error.textContent=err.message;error.hidden=false;button.disabled=false;}
 };
}

function deletionPanel(section,api,{pending,requiresPassword},message=''){
 const word=pending?'CANCEL':'DELETE';
 section.innerHTML=`<h2>Account deletion</h2>
  <div role="status" tabindex="-1">${message?`<p>${E(message)}</p>`:''}
   ${pending?`<p><strong>Pending review</strong> · ${E(new Date(pending.requestedAt*1000).toLocaleString())}</p>
    <p class="input-note">Request ID: <small>${E(pending.id)}</small></p>
    <p>Your account is still active. You can withdraw this request while it is pending.</p>`:
    '<p>Request permanent deletion of your account, saved comics and photos. An administrator will review your request. Your account stays active until deletion.</p>'}
  </div>
  <p class="input-note">Deletion does not issue a refund. Required payment and refund records may be retained.</p>
  <details><summary>${pending?'Withdraw deletion request':'Request account deletion'}</summary>
   <form id="deletion-request-form">
    ${requiresPassword?'<label class="field">PanelPlay password<input name="deletionPassword" type="password" required autocomplete="current-password" maxlength="256"></label>':
     '<p>Sign in with Google within 10 minutes before confirming. If needed, sign out and sign back in first.</p>'}
    <label class="field">Type ${word} to confirm<input name="confirmation" required autocomplete="off" autocapitalize="characters" spellcheck="false" pattern="${word}"></label>
    <p role="alert" class="error-inline" hidden></p>
    <button type="submit" class="btn">${pending?'Confirm Withdrawal':'Submit Deletion Request'}</button>
   </form>
  </details>`;
 if(message)section.querySelector('[role=status]').focus();
 section.querySelector('form').onsubmit=async event=>{
  event.preventDefault();
  const form=event.currentTarget,button=form.querySelector('button'),error=form.querySelector('[role=alert]');
  if(button.disabled||!form.reportValidity())return;
  const body={confirmation:form.elements.confirmation.value};
  if(pending)body.requestId=pending.id;
  if(requiresPassword){body.password=form.elements.deletionPassword.value;form.elements.deletionPassword.value='';}
  button.disabled=true;error.hidden=true;
  try{
   const result=await api('/account/deletion-request',{method:pending?'DELETE':'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
   deletionPanel(section,api,result,pending?'Deletion request withdrawn.':'Deletion request submitted for review.');
  }catch(err){error.textContent=err.message;error.hidden=false;button.disabled=false;}
 };
}
