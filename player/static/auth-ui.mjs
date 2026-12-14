import {requestVerification} from './email-verification.mjs';
const E=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const googleMark='<svg class="google-mark" viewBox="0 0 24 24" aria-hidden="true"><path fill="#4285F4" d="M22.56 12.25c0-.73-.06-1.42-.19-2.09H12v3.96h5.92a5.07 5.07 0 0 1-2.2 3.32v2.76h3.56c2.08-1.92 3.28-4.74 3.28-7.95Z"/><path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.56-2.76c-.98.66-2.24 1.06-3.72 1.06-2.87 0-5.3-1.94-6.17-4.54H2.15v2.84A11 11 0 0 0 12 23Z"/><path fill="#FBBC05" d="M5.83 14.1A6.6 6.6 0 0 1 5.48 12c0-.73.13-1.43.35-2.1V7.06H2.15A11 11 0 0 0 1 12c0 1.78.43 3.45 1.15 4.94l3.68-2.84Z"/><path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15A10.56 10.56 0 0 0 12 1a11 11 0 0 0-9.85 6.06L5.83 9.9C6.7 7.3 9.13 5.38 12 5.38Z"/></svg>';
export function googleButton(enabled,label='Continue with Google',id='google-login'){
 return `<button class="google-signin" id="${id}" type="button" ${enabled?'':'disabled'}>${googleMark}<span>${label}</span></button>`;
}
export async function beginGoogle({api},options={}){
 let next='#works';try{next=sessionStorage.getItem('panelplay:after-login')||next;}catch{}
 const result=await api('/auth/google/start',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({returnTo:location.search+next,...options})});
 const url=new URL(result.url);if(url.protocol!=='https:'||url.hostname!=='accounts.google.com')throw new Error('Google sign-in could not open. Please try again.');
 location.assign(url.href);
}
export function authView(ctx,mode){
 const {main,api,state,token,refreshAccount,notify}=ctx,signup=mode==='signup',recover=mode==='recover',emailStep=!signup&&!recover;
 main.innerHTML=`<div class="auth-scene"><div class="auth-art" aria-hidden="true"><div><span class="eyebrow">YOUR COMEBACK. YOUR RULES.</span><h2>Your next chapter starts with you.</h2></div></div><section class="auth-page panel"><a class="back" href="#home">Back to Stories</a><span class="brand-word auth-brand">panel<span>play</span></span><span class="eyebrow">${signup?'YOUR STORY STARTS HERE':'WELCOME BACK'}</span><h1>${recover?'Recover your account':signup?'Create an account':'Log in'}</h1><p>${recover?'Use your private recovery key to set a new password.':signup?'Create an account to keep your comics and credits together.':'Pick up your story right where you left it.'}</p>${!recover?`${googleButton(state.googleEnabled)}${state.googleEnabled?'':'<p class="input-note google-unavailable">Google sign-in is not available yet. You can continue with email.</p>'}<div class="auth-divider"><span>OR</span></div>`:''}${signup&&state.localSetupPending?'<p class="hint">The first account on this computer will keep its existing comics and credit balance.</p>':''}<form id="auth-form">${signup?'<label class="field">Display name<input name="name" maxlength="30" required autocomplete="nickname"></label>':''}${recover?'<label class="field">Recovery key<input type="password" name="recoveryKey" required autocomplete="off" spellcheck="false"></label>':'<label class="field">Email address<input type="email" name="email" maxlength="254" required autocomplete="email" autocapitalize="none" spellcheck="false"></label>'}<div id="email-password" ${emailStep?'hidden':''}><label class="field">${recover?'New password':'Password'}<input type="password" name="${recover?'newPassword':'password'}" ${emailStep?'disabled':''} ${signup||recover?'minlength="12"':''} maxlength="256" required autocomplete="${signup||recover?'new-password':'current-password'}" aria-describedby="password-note"></label><p class="input-note" id="password-note">${signup||recover?'At least 12 characters. Password managers and paste are welcome.':'Use your PanelPlay password. Your Google password is entered only on Google.'}</p></div><p id="auth-error" class="error-inline" role="alert" ${state.oauthError?'':'hidden'}>${E(state.oauthError||'')}</p><button class="btn ${emailStep?'':'primary'} wide" type="submit" id="email-submit">${emailStep?'Continue with email':recover?'Reset Password':'Create Account'}</button></form><div class="auth-links">${signup?'<span>Already have an account? <a href="#login">Sign In</a></span>':recover?'<a href="#login">Back to Sign In</a>':'<span>New here? <a href="#signup">Create Account</a></span><a href="#recover">Recover with a saved key</a>'}</div></section></div>`;
 state.oauthError=null;
 const form=main.querySelector('#auth-form');let needsPassword=emailStep;
 main.querySelector('#google-login')?.addEventListener('click',async event=>{
  const button=event.currentTarget,error=form.querySelector('#auth-error');button.disabled=true;button.setAttribute('aria-busy','true');error.hidden=true;
  try{await beginGoogle(ctx);}catch(err){error.textContent=err.message;error.hidden=false;button.disabled=false;button.removeAttribute('aria-busy');}
 });
 form.onsubmit=async event=>{
  event.preventDefault();const button=form.querySelector('#email-submit'),error=form.querySelector('#auth-error');
  if(needsPassword){needsPassword=false;main.querySelector('#email-password').hidden=false;form.elements.password.disabled=false;button.textContent='Sign In';button.classList.add('primary');form.elements.password.focus();return;}
  button.disabled=true;button.setAttribute('aria-busy','true');error.hidden=true;
  try{
   const result=await api('/auth/'+(recover?'recover':signup?'register':'login'),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.fromEntries(new FormData(form)))});
   if(token!==state.route)return;
   if(result.needsAccount){notify('Your workspace is restored. Create an account to secure it.');location.hash='#signup';return;}
   Object.assign(state,result);await refreshAccount();
   let next='#works';try{next=sessionStorage.getItem('panelplay:after-login')||next;sessionStorage.removeItem('panelplay:after-login');}catch{}
   if(signup&&state.user?.emailVerificationRequired){requestVerification(state,next,true);return;}
   location.hash=/^#(cast(?:\/[a-z0-9-]+)?|works|work\/[a-zA-Z0-9_-]+|coins|profile)$/.test(next)?next:'#works';
  }catch(err){if(token===state.route){error.textContent=err.message;error.hidden=false;}}
  finally{button.disabled=false;button.removeAttribute('aria-busy');}
 };
}
