// Never store a code in the URL, browser storage or navigation state.
const destination = hash => /^#(cast(?:\/[a-z0-9-]+)?|works|work\/[A-Za-z0-9_-]+|coins|profile)$/.test(hash) ? hash : '#works';

export function requestVerification(state, next=location.hash, autoSend=false){
 if(location.hash==='#verify')return;
 if(next&&!['#login','#signup','#recover'].includes(next))state.afterVerification=destination(next);
 state.sendOnVerification=autoSend;
 location.replace('#verify');
}

export async function verificationView({main,state,api,token,notify,refreshAccount}){
 const next=destination(state.afterVerification);
 const autoSend=!!state.sendOnVerification;
 state.sendOnVerification=false;
 const fresh=await api('/auth/me');
 if(token!==state.route)return;
 Object.assign(state,fresh);
 if(!fresh.user?.emailVerificationRequired){await refreshAccount();if(token===state.route)location.replace(next);return;}
 main.innerHTML=`<div class="auth-scene email-verification-scene"><section class="panel auth-page">
   <h1>Verify your email</h1>
   <p>Use the six-digit code for <strong id="verification-email"></strong> to finish signing in.</p>
   <p class="hint" role="status" id="verification-status"></p>
   <form id="verification-form">
    <label class="field">Email code<input name="code" autocomplete="one-time-code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" required></label>
    <button class="btn primary wide" type="submit">Verify Email</button>
   </form>
   <button type="button" class="btn wide" id="send-code">Send Code</button>
   <p class="error-inline" role="alert" hidden></p>
   <div class="auth-links"><button type="button" class="btn text" data-logout>Sign Out</button></div>
  </section></div>`;
 main.querySelector('#verification-email').textContent=fresh.user.email;
 const form=main.querySelector('#verification-form'), submit=form.querySelector('button'), send=main.querySelector('#send-code');
 const status=main.querySelector('#verification-status'), error=main.querySelector('[role=alert]');
 const busy=value=>{send.disabled=value;submit.disabled=value;error.hidden=true;};
 const fail=err=>{busy(false);status.textContent='';error.textContent=err.message;error.hidden=false;};
 send.onclick=async()=>{
  if(send.disabled)return;
  busy(true);status.textContent='Sending a code…';
  try{
   await api('/auth/email/send',{method:'POST'});
   if(token!==state.route)return;
   busy(false);send.textContent='Resend Code';
   status.textContent='Check your inbox or spam folder. The newest code expires in 10 minutes. You can resend after a minute.';
   form.reset();form.elements.code.focus();
  }catch(err){fail(err);}
 };
 form.onsubmit=async event=>{
  event.preventDefault();
  if(submit.disabled||!form.reportValidity())return;
  busy(true);status.textContent='Checking code…';
  try{
   const result=await api('/auth/email/verify',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({code:form.elements.code.value})});
   if(token!==state.route)return;
   form.reset();Object.assign(state,result);delete state.afterVerification;
   await refreshAccount();if(token!==state.route)return;
   notify('Email verified.');location.replace(next);
  }catch(err){fail(err);}
 };
 if(autoSend)await send.onclick();
}
