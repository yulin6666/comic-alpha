import {photoNotice,photoConsent,photoJob,storageChoice} from './photo-privacy.mjs';
import {setupPhotoLibrary,collectChoices} from './saved-photos.mjs';
import {googleButton,beginGoogle} from './auth-ui.mjs';
import {setupRecoveryPanel} from './payments-ui.mjs';
import {addAccountFeedback} from './account-feedback.mjs';
export {walletView} from './payments-ui.mjs';
const E=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const $=(s,r=document)=>r.querySelector(s);
const choiceKey=episode=>'panelplay:episode:'+episode.id;
const episodeAPI=storyId=>storyId&&storyId!=='rain'?'/stories/'+encodeURIComponent(storyId):'/episode';
const episodeHash=episode=>episode.id==='rain'?'/#episode':'/stories/'+encodeURIComponent(episode.id);
export const artwork=(id,cls='')=>`<div class="cover-art cover-${E(id)} ${cls}" role="img" aria-label="Original revenge comic artwork"></div>`;
const coverSrcSet=url=>typeof url==='string'&&url.endsWith('-scene-cover-v2.webp')?`srcset="${E(url.replace('-scene-cover-v2.webp','-320-v1.webp'))} 320w, ${E(url)} 640w"`:'';
const storyCard=(s,i)=>`<article class="catalog-story"><a class="catalog-link" href="${E(s.href)}" aria-label="${E(s.title)} · Read the free opening"><div class="catalog-art"><img src="${E(s.imageUrl)}" ${coverSrcSet(s.imageUrl)} sizes="(max-width: 700px) 45vw, (max-width: 900px) 30vw, 260px" alt="${E(s.title)} cover" width="640" height="854" ${i>1?'loading="lazy"':'fetchpriority="high"'}></div><div class="catalog-copy"><span class="catalog-category">${E(s.category)}</span><h3>${E(s.displayTitle||s.title)}</h3><p>${E(s.subtitle)}</p><span class="catalog-action">Read the opening <span aria-hidden="true">↗</span></span></div></a></article>`;
export async function homeView({main,api,state,token}){
 const [catalog,works]=await Promise.all([api('/catalog'),state.authenticated&&!state.user?.emailVerificationRequired?api('/productions'):Promise.resolve({items:[]})]);if(token!==state.route)return;
 const groups=(catalog.groups||[]).map(group=>({...group,items:catalog.items.filter(item=>item.group===group.id)})).filter(group=>group.items.length);
 const featured=catalog.items.find(item=>item.id==='cheap-ex')||catalog.items[0];
 main.innerHTML=`<section class="discovery-hero" aria-labelledby="home-title"><div class="discovery-copy"><span class="eyebrow">INTERACTIVE COMICS, STARRING YOU</span><h1 id="home-title">Star in your own<br><em>interactive comic.</em></h1><p>Cast My Comic turns two photos into the lead and co-star of an interactive comic. Read a free opening, choose what happens next, then create your own edition.</p><button class="btn primary large" id="choose-story">Find My Story <span aria-hidden="true">↓</span></button><span class="discovery-note"><a href="/comic-examples">See three free examples</a> · <a href="/how-it-works">How it works</a></span></div>${featured?`<a class="discovery-art" href="${E(featured.href)}" aria-label="Read ${E(featured.title)}"><img src="${E(featured.imageUrl)}" ${coverSrcSet(featured.imageUrl)} sizes="(max-width: 700px) 116px, 42vw" alt="${E(featured.title)} cover" width="640" height="854"><div class="discovery-caption"><span>YOUR FACE. YOUR NEXT CHAPTER.</span><strong>A familiar feeling.<br>A choice of your own.</strong></div></a>`:''}</section><ol class="journey-strip" aria-label="How it works"><li><span>01</span><div><strong>Find your moment</strong><p>Start with a free comic opening.</p></div></li><li><span>02</span><div><strong>Choose your response</strong><p>Your decisions lead to different branches.</p></div></li><li><span>03</span><div><strong>See yourself in it</strong><p>Add two photos. Draw your version from scene one.</p></div></li></ol><div class="direct-series" id="choose-stories"><h2 id="catalog-title" class="sr-only" tabindex="-1">Browse comic series</h2>${groups.map(group=>`<section class="mood-stories" id="mood-${E(group.id)}" aria-labelledby="heading-${E(group.id)}"><div class="mood-section-heading"><div><span class="eyebrow">${E(group.hint)}</span><h2 id="heading-${E(group.id)}" tabindex="-1">${E(group.title)}</h2><p>${E(group.description)}</p></div></div><div class="story-grid">${group.items.map(storyCard).join('')}</div></section>`).join('')}</div>${!catalog.items.length?'<section class="empty"><h2>New stories are on the way.</h2><p>Come back soon for your next chapter.</p></section>':''}<section class="personal-story-invite"><span class="eyebrow">MORE THAN WATCHING SOMEONE ELSE’S STORY</span><h2>What would <em>you</em> do?</h2><p>Try the opening first. When a story speaks to you, add your photos and character names. We’ll draw your own edition—and you’ll choose where it goes.</p><button class="btn primary" data-return-moods>Find My Story</button><small>Personalized pages use credits. Your comic saves as you go.</small></section>${works.items.length?`<section class="continue-section"><div><span class="eyebrow">YOUR LIBRARY</span><h2>Your next chapter is waiting.</h2></div><a class="btn" href="#works">Open My Comics</a></section>`:''}`;
 const jump=target=>{const heading=target.querySelector('.mood-section-heading h2')||target.querySelector('h2');if(heading){heading.tabIndex=-1;heading.focus({preventScroll:true});}target.scrollIntoView({block:'start',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});};
 $('#choose-story').onclick=()=>jump($('#choose-stories'));
 main.querySelector('[data-return-moods]').onclick=()=>jump($('#choose-stories'));
 main.querySelectorAll('.catalog-link,.discovery-art').forEach(link=>link.addEventListener('click',()=>{const id=link.pathname.match(/^\/stories\/([a-z0-9-]+)$/)?.[1]||link.hash.split('/')[1];try{sessionStorage.removeItem(choiceKey({id}));}catch{}}));
}
function chosenRoute(episode){
 try{const cached=JSON.parse(sessionStorage.getItem(choiceKey(episode)));if(Array.isArray(cached)&&cached[0]===episode.startPageId&&episode.choices.some(choice=>choice.targetPageId===cached[1]))return cached.slice(0,2);}catch{}
 return null;
}
function saveChoice(episode,choice){
 const route=[episode.startPageId,...(choice?[choice.targetPageId]:[])];
 try{sessionStorage.setItem(choiceKey(episode),JSON.stringify(route));}catch{}
 return route;
}
function storyIntroduction(intro){
 if(!intro?.paragraphs?.length)return '';
 return `<section class="story-introduction" aria-labelledby="story-intro-title"><div class="story-intro-heading"><h2 id="story-intro-title">Before the first scene</h2>${intro.genre?`<span class="story-genre">${E(intro.genre)}</span>`:''}</div><div class="story-intro-copy">${intro.paragraphs.map(paragraph=>`<p>${E(paragraph)}</p>`).join('')}</div>${intro.characters?.length?`<dl class="story-cast">${intro.characters.map(character=>`<div><dt>${E(character.name)}</dt><dd>${E(character.role)}</dd></div>`).join('')}</dl>`:''}<a class="story-start" href="#comic-opening" data-start-reading>Start reading <span aria-hidden="true">↓</span></a></section>`;
}
function openingTranscript(panels){
 if(!panels?.some(panel=>panel.length))return '';
 return `<details class="opening-transcript"><summary>Read the dialogue as text</summary><ol>${panels.map((panel,index)=>panel.length?`<li value="${index+1}"><strong>Panel ${index+1}</strong>${panel.map(line=>`<p><b>${E(line.speaker||(line.kind==='message'?'Text message':'Narration'))}:</b> ${E(line.text)}</p>`).join('')}</li>`:'').join('')}</ol></details>`;
}
export async function episodeView({main,api,state,token,notify,storyId}){
 const episode=await api(episodeAPI(storyId));if(token!==state.route)return;
 const page=episode.pages[0],preview=episode.choicePreview;
 const teaser=preview?`<section id="choice-preview" class="choice-preview" data-choice-preview hidden aria-labelledby="choice-preview-title"><span class="eyebrow">TEXT-ONLY PREVIEW · ORIGINAL CAST</span><h3 id="choice-preview-title" tabindex="-1"></h3><p data-preview-text></p><button class="btn primary" type="button" data-personalize-choice aria-describedby="choice-preview-next">Make This Story Mine</button><small id="choice-preview-next">${state.authenticated?'Start at scene one with two photos. ':'Sign in to personalize with two photos. '}Your first move carries over.</small></section>`:'';
 main.innerHTML=`<div class="episode-heading"><a class="back" href="/">Back to Home</a><div><span class="eyebrow">THE OPENING · FREE PREVIEW</span><h1>${E(episode.title)}</h1><p>${E(episode.description)}</p></div><span class="pill">Free Opening</span></div>${storyIntroduction(episode.introduction)}<section class="episode-reader" id="comic-opening" aria-label="Comic opening"><div class="canvas episode-canvas" tabindex="-1"><img class="episode-image" role="button" tabindex="0" src="${E(page.imageUrl)}" alt="${E(episode.title)} opening comic page"></div><section class="reader-choices" aria-label="Your next move"><div class="reader-choice-heading"><strong>What will you do next?</strong>${preview?`<span class="reader-preview-hint">Try a choice free. No account or photos.</span>`:''}</div><div class="reader-choice-grid">${episode.choices.map((choice,i)=>`<button class="btn reader-choice" data-episode-choice="${i}" ${preview?'aria-pressed="false" aria-controls="choice-preview"':''}><span>${choice.id}</span>${E(choice.text)}</button>`).join('')||'<button class="btn reader-choice" data-start-casting>Make It Mine with Photos</button>'}</div>${teaser}</section>${openingTranscript(episode.openingDialogue)}<p class="episode-note">Choose your move, upload two photos, and create your comic from the first scene. <a href="/how-it-works">How it works</a> · <a href="/comic-examples">See more examples</a></p></section>`;
 main.querySelector('[data-start-reading]')?.addEventListener('click',event=>{event.preventDefault();const canvas=main.querySelector('.episode-canvas');main.querySelector('#comic-opening').scrollIntoView({block:'start',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});canvas.focus({preventScroll:true});});
 const castChoice=choice=>{state.pendingChoice={storyId:episode.id,route:saveChoice(episode,choice)};location.hash='#cast/'+episode.id;};
 const choices=main.querySelectorAll('[data-episode-choice]');
 let previewedChoice=null;
 choices.forEach(button=>button.onclick=()=>{
  const choice=episode.choices[Number(button.dataset.episodeChoice)],beat=preview?.[choice.id];
  const result=main.querySelector('[data-choice-preview]');
  if(!beat||!result){castChoice(choice);return;}
  previewedChoice=choice;
  choices.forEach(control=>control.setAttribute('aria-pressed',String(control===button)));
  const title=result.querySelector('h3');
  title.textContent=beat.title;
  result.querySelector('[data-preview-text]').textContent=beat.text;
  result.hidden=false;
  title.focus();
 });
 main.querySelector('[data-personalize-choice]')?.addEventListener('click',()=>{if(previewedChoice)castChoice(previewedChoice);});
 main.querySelector('[data-start-casting]')?.addEventListener('click',()=>castChoice(null));
}
const upload=(key,title,name)=>`<section class="cast-upload" data-photo-slot="${key}"><h3>${title}</h3><label class="field cast-name">Name in your comic<input type="text" name="${key}Name" value="${E(name)}" maxlength="100" required autocomplete="${key==='self'?'name':'off'}" aria-label="${key==='self'?'Your character name':'Co-star character name'}"></label><label class="upload large-upload"><input type="file" name="${key}Photo" accept="image/png,image/jpeg,image/webp" required aria-label="Upload ${title} photo" aria-describedby="${key}-help ${key}-error"><svg class="upload-symbol" aria-hidden="true" viewBox="0 0 48 48" fill="none"><circle cx="24" cy="16" r="8"/><path d="M9 42v-5a15 15 0 0 1 30 0v5M34 12h10m-5-5v10"/></svg><strong>Choose a Photo</strong></label><div class="photo-actions" hidden><button class="btn" type="button" data-photo-replace="${key}">Replace</button><button class="btn text danger" type="button" data-photo-remove="${key}">Remove</button></div><small id="${key}-help">JPG / PNG / WebP · Up to 12 MB</small><p class="error-inline photo-error" id="${key}-error" role="alert" hidden></p></section>`;
export async function castingView({main,api,state,token,notify,storyId}){
 const episode=await api(episodeAPI(storyId));if(token!==state.route)return;
 const pending=state.pendingChoice?.storyId===episode.id?state.pendingChoice.route:null;
 const pendingValid=Array.isArray(pending)&&pending[0]===episode.startPageId&&(episode.choices.some(choice=>choice.targetPageId===pending[1])||(!episode.choices.length&&pending.length===1));
 const route=pendingValid?pending:chosenRoute(episode);
 if(!route){location.replace(episodeHash(episode));return;}
 state.pendingChoice={storyId:episode.id,route};
 const selected=episode.choices.find(choice=>choice.targetPageId===route[1]);
 main.innerHTML=`<div class="cast-page"><a class="back" href="${E(episodeHash(episode))}">Back to the Opening</a><section class="episode-casting" id="episode-casting"><span class="eyebrow">${E(episode.title)}</span><h1>This time, you take the lead.</h1><p>Choose your character names and select photos for you and your co-star. We will draw your edition from scene one, keep your first choice, and let you decide what comes next.</p>${selected?`<div class="selected-choice" role="status"><span>Your first move</span><strong>${E(selected.text)}</strong></div>`:''}<form id="episode-cast-form"><div class="casting-pair">${upload('self','You · The lead',episode.characters.self.name)}${upload('opponent','Your co-star',episode.characters.opponent.name)}</div><p class="input-note">Use clear solo portraits with unobstructed faces. <a class="text-link" href="/photo-guide" target="_blank" rel="noopener">Photo tips (opens in a new tab)</a></p>${state.hosted?photoNotice+photoConsent+storageChoice:'<p class="input-note">Photos are sent to OpenAI when you generate a page.</p>'}<p class="error-inline" id="episode-cast-error" role="alert" hidden></p><button class="btn primary large wide" type="submit">Create My Comic from Scene One</button><p class="input-note">Start with scene one · 300 credits · Automatically saved</p></form></section></div>`;
 const form=$('#episode-cast-form');
 form.querySelectorAll('input[type=file]').forEach(input=>{
  const slot=input.closest('.cast-upload'),label=input.closest('.upload'),error=slot.querySelector('.photo-error'),actions=slot.querySelector('.photo-actions');
  let previewURL=null,revision=0;
  const clear=()=>{revision++;if(previewURL){URL.revokeObjectURL(previewURL);previewURL=null;}label.querySelector('img')?.remove();label.classList.remove('has-photo');actions.hidden=true;input.value='';input.setCustomValidity('');input.removeAttribute('aria-invalid');error.hidden=true;};
  input.addEventListener('panelplay:clear-upload',clear);
  slot.querySelector('[data-photo-replace]').onclick=()=>input.click();
  slot.querySelector('[data-photo-remove]').onclick=()=>{clear();input.focus();};
  input.onchange=async()=>{
   const file=input.files[0];if(!file)return;const current=++revision;error.hidden=true;input.setCustomValidity('');input.removeAttribute('aria-invalid');
   const fail=message=>{clear();error.textContent=message;error.hidden=false;input.setAttribute('aria-invalid','true');input.setCustomValidity(message);};
   if(file.size>12*1024*1024){fail('Each photo must be 12 MB or smaller.');return;}
   if(file.type&&!['image/jpeg','image/png','image/webp'].includes(file.type)){fail('Upload a valid JPG, PNG or WebP photo.');return;}
   const url=URL.createObjectURL(file),image=new Image();image.src=url;image.alt='Character photo preview';
   try{await image.decode();if(current!==revision){URL.revokeObjectURL(url);return;}if(Math.min(image.width,image.height)<64||image.width*image.height>30000000){URL.revokeObjectURL(url);fail('Photos must be at least 64×64 pixels and no more than 30 megapixels.');return;}}
   catch{URL.revokeObjectURL(url);if(current===revision)fail('Upload a valid JPG, PNG or WebP photo.');return;}
   if(previewURL)URL.revokeObjectURL(previewURL);previewURL=url;state.photoURLs.push(url);label.querySelector('img')?.remove();label.prepend(image);label.classList.add('has-photo');actions.hidden=false;
  };
 });
 if(state.hosted)setupPhotoLibrary(form,api);
 form.onsubmit=async event=>{
  event.preventDefault();const button=form.querySelector('[type=submit]'),error=$('#episode-cast-error');button.disabled=true;button.setAttribute('aria-busy','true');form.setAttribute('aria-busy','true');button.textContent='Saving your cast…';error.hidden=true;let created;
  try{
   const body=new FormData(form);body.set('route',JSON.stringify(route));
   const photos=state.hosted?await collectChoices(form,api,{active:()=>token===state.route}):null;
   if(token!==state.route)return;
   if(state.hosted){for(const key of ['selfPhoto','opponentPhoto','selfPhotoId','opponentPhotoId','storageConsent'])body.delete(key);}
   created=await api(episodeAPI(episode.id)+'/cast',{method:'POST',body});if(token!==state.route)return;
   if(state.hosted)state.photoSession={id:created.id,...photos};
   button.textContent='Drawing your first scene…';
   const graph=created.source.interaction,first=graph?graph.pageIds.indexOf(graph.startPageId):0;
   await api(`/productions/${created.id}/generate`,state.hosted?photoJob([first],photos):{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pages:[first]})});
   if(token===state.route)location.hash='#work/'+created.id;
  }catch(err){if(created){if(token===state.route){location.hash='#work/'+created.id;notify('Your comic is saved. '+err.message);}}else{error.textContent=err.message;error.hidden=false;button.disabled=false;button.removeAttribute('aria-busy');form.removeAttribute('aria-busy');button.textContent='Try Creating My Comic Again';}}

 };
}
export async function profileView({main,api,state,token,notify,refreshAccount}){
 const account=await api('/account');if(token!==state.route)return;
 main.innerHTML=`<div class="page-heading"><div><span class="eyebrow">YOUR ACCOUNT</span><h1>Your Story. Your Space.</h1><p>Your comics and credits stay with your account.</p></div><button class="btn" data-logout>Sign Out</button></div><div class="profile-grid"><div><form id="profile-form" class="panel"><div class="profile-avatar">${E(account.name.slice(0,1))}</div><h2>Your Profile</h2><p class="account-email">${E(state.user?.email)}</p><label class="field">Display name<input name="name" value="${E(account.name)}" maxlength="30" required autocomplete="nickname"></label><button class="btn primary" type="submit">Save Name</button></form>${state.user?.hasPassword===false?'<section class="panel password-panel"><h2>Signed in with Google</h2><p>Use your Google account to sign in. A PanelPlay password is not required.</p></section>':`<form id="password-form" class="panel password-panel"><h2>Change Password</h2><label class="field">Current password<input name="currentPassword" type="password" required maxlength="256" autocomplete="current-password"></label><label class="field">New password<input name="newPassword" type="password" required minlength="12" maxlength="256" autocomplete="new-password"></label><p class="input-note">Use at least 12 characters. Changing it signs out other sessions.</p><p class="error-inline" id="password-error" role="alert" hidden></p><button class="btn" type="submit">Update Password</button></form>`}<section class="panel google-account"><h2>Google Sign-In</h2>${state.user?.googleLinked?'<span class="pill">Google connected</span><p>Continue with Google to return to this same account.</p>':`${state.googleEnabled?`<form id="connect-google-form"><label class="field">Current PanelPlay password<input name="currentPassword" type="password" maxlength="256" required autocomplete="current-password"></label>${googleButton(true,'Connect Google','connect-google')}<p class="input-note">Choose the Google account with the same email address. Your comics and credits stay here.</p><p id="google-link-error" class="error-inline" role="alert" hidden></p></form>`:'<p>Google sign-in is not available yet.</p>'}`}</section></div><section class="panel" id="account-recovery"></section></div>`;
 if(state.hosted&&state.user)addAccountFeedback({main,api});
 setupRecoveryPanel($('#account-recovery'),{api,account});
 if(state.oauthError){notify(state.oauthError);state.oauthError=null;}
 const connectForm=$('#connect-google-form');
 if(connectForm){$('#connect-google').type='submit';connectForm.onsubmit=async event=>{
  event.preventDefault();const form=connectForm;if(!form.reportValidity())return;
  const button=$('#connect-google'),error=$('#google-link-error');button.disabled=true;error.hidden=true;
  try{await beginGoogle({api},{link:true,currentPassword:form.elements.currentPassword.value,returnTo:'#profile'});}
  catch(err){error.textContent=err.message;error.hidden=false;button.disabled=false;}
 };}
 $('#profile-form').onsubmit=async event=>{event.preventDefault();const button=event.target.querySelector('button');button.disabled=true;try{await api('/account',{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:event.target.elements.name.value})});await refreshAccount();notify('Display name saved.');}catch(error){notify(error.message);}finally{button.disabled=false;}};
 if($('#password-form'))$('#password-form').onsubmit=async event=>{
  event.preventDefault();const form=event.currentTarget,button=form.querySelector('button'),error=$('#password-error');button.disabled=true;error.hidden=true;
  try{const result=await api('/auth/password',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.fromEntries(new FormData(form)))});Object.assign(state,result);form.reset();notify('Password updated. Other sessions have been signed out.');}
  catch(err){error.textContent=err.message;error.hidden=false;}finally{button.disabled=false;}
 };
}
