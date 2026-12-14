import {photoNotice,photoConsent,photoJob,storageChoice} from './photo-privacy.mjs';
import {setupPhotoLibrary,collectChoices} from './saved-photos.mjs';
import {BranchReader} from './branch-reader.mjs';
import {homeView,episodeView,castingView,walletView,profileView,artwork} from './experience.mjs';
import {authView} from './auth-ui.mjs';
import {requestVerification,verificationView} from './email-verification.mjs';
import {setupImageViewer} from './image-viewer.mjs';
const $=(selector,root=document)=>root.querySelector(selector);
const E=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const countLabel=(n,word)=>`${n} ${word}${n===1?'':'s'}`;
const main=$('#main');
const state={firstRoute:true,work:null,page:0,reader:null,route:0,timer:null,photoURLs:[],photoSession:null,authenticated:false};
const labels={ready:'Cast ready',queued:'Queued',generating:'Drawing',writing:'Preparing your story',completed:'Comic saved',partial:'Your first pages are ready',failed:'Ready to retry',interrupted:'Ready to continue'};
const busy=work=>['queued','generating','writing'].includes(work?.status);
let toastTimer;
function notify(message){$('#toast').textContent=message;$('#toast').classList.add('visible');clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('#toast').classList.remove('visible'),6500);}
async function api(path,options={}){
 if(state.csrfToken)options={...options,headers:{...options.headers,'X-CSRF-Token':state.csrfToken}};
 let response;try{response=await fetch('/api'+path,options);}catch{throw new Error('Unable to connect. Please try again shortly.');}
 if(response.status===401){const error=await response.json();if(error.loginUrl){state.authenticated=false;state.photoSession=null;refreshAccount();requestLogin();}throw new Error(error.error||'Sign in to continue.');}
 const data=await response.json();
 if(response.status===403&&data.code==='email_verification_required'){
  if(state.user)state.user.emailVerificationRequired=true;
  refreshAccount();requestVerification(state);
 }
 if(!response.ok)throw new Error(data.error||'Something went wrong. Please try again.');return data;
}
const jsonPost=(path,body,method='POST')=>api(path,{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
async function gallery(token){
 const data=await api('/productions');if(token!==state.route)return;
 main.innerHTML=`<div class="page-heading"><div><span class="eyebrow">YOUR COMIC COLLECTION</span><h1>Your Comics. Your Comebacks.</h1><p>Continue your story, explore another ending, and keep every high point.</p></div><span class="pill neutral">${countLabel(data.items.length,'comic')}</span></div><div class="library-actions"><a class="btn primary" href="/">Choose a Story</a></div>${data.items.length?`<div class="library-grid">${data.items.map(item=>`<a class="book-card" href="#work/${E(item.id)}"><div class="book-art">${item.thumbnail?`<img src="${E(item.thumbnail)}" alt="${E(item.title)} comic cover" loading="lazy">`:artwork(item.scenario||'ex')}</div><div class="card-copy"><h2>${E(item.title)}</h2><div class="book-status"><span class="pill">${E(labels[item.status]||'Saved')}</span></div><p>${countLabel(item.completedPages,'page')} drawn · ${item.routePageCount?`Each path: ${item.routePageCount} pages`:`${item.pageCount} pages`}</p><div class="card-meta"><span>All pages and versions saved</span><strong>Continue Reading</strong></div></div></a>`).join('')}</div>`:`<section class="empty"><h2>Your first comeback starts here.</h2><p>Read the opening, choose your move, then upload photos to take the lead.</p><a class="btn primary" href="/">Choose a Story</a></section>`}`;
}
function requestLogin(){
 const next=location.hash;
 if(!['#login','#signup','#recover'].includes(next))try{sessionStorage.setItem('panelplay:after-login',next);}catch{}
 location.hash='#login';
}
async function logout(){
 try{await jsonPost('/auth/logout',{});state.photoSession=null;Object.keys(sessionStorage).filter(key=>key.startsWith('panelplay:episode:')).forEach(key=>sessionStorage.removeItem(key));sessionStorage.removeItem('panelplay:after-login');history.replaceState(null,'','/#home');location.reload();}catch(error){notify(error.message);}
}
function routeIndices(){return state.reader.enabled?[...state.reader.history,state.reader.index]:Array.from({length:state.page+1},(_,i)=>i);}
function routeIds(){return routeIndices().map(i=>state.work.source.interaction?.pageIds[i]??String(i));}
function plannedIndices(){
 const source=state.work.source,planned=state.work.selectedRoute,current=routeIds();
 if(planned&&current.every((id,i)=>planned[i]===id))return planned.map(id=>source.interaction?source.interaction.pageIds.indexOf(id):Number(id));
 return routeIndices();
}
async function persistReading(){
 const id=state.work?.id;if(!id)return;
 const token=state.route,path=routeIds();
 state.readingQueue=(state.readingQueue||Promise.resolve()).catch(()=>{}).then(async()=>{const result=await jsonPost(`/productions/${id}/reading`,{route:path},'PUT');if(token===state.route&&state.work?.id===id)state.work.reading=result.reading;});
 try{await state.readingQueue;}catch(error){notify('Reading position could not be saved: '+error.message);}
}
function progressPanel(work){
 const count=Object.values(work.pages).filter(page=>page.versions?.length).length,job=work.job;
 return `<div class="status-box ${['failed','interrupted'].includes(work.status)?'error':''}" role="status"><strong>${E(labels[work.status]||'Comic saved')}</strong><p>${busy(work)?`${work.status==='queued'?'Your task is queued':work.status==='writing'?'Preparing your story':`Drawing page ${job?.currentPage||1}`}. You can leave this page and return later.`:`${countLabel(count,'page')} saved to ${state.hosted?'your workspace':'this computer'}.`}</p>${job?.error?`<p role="alert">${E(job.error)}</p>`:''}${busy(work)&&work.status!=='writing'?`<progress class="progress" max="${job.total}" value="${job.completed}" aria-label="Comic drawing progress"></progress>`:''}</div>`;
}
function characterNamesHTML(work,roles,running){
 if(!work.canRenameCharacters)return '';
 return `<details class="character-names"><summary>Change Character Names</summary><form id="character-names-form">${roles.map((role,i)=>`<label class="field">${work.experience==='episode-recast'?(i?'Your co-star’s name':'Your name in the story'):`Character ${i+1} name`}<input name="${role}Name" value="${E(work.characters[role].name)}" maxlength="100" required ${running?'disabled':''} autocomplete="off"></label>`).join('')}<p class="input-note">New drawings use these names. Redraw saved pages to update the names inside them.</p><p class="error-inline" id="character-names-error" role="alert" hidden></p><button class="btn wide" type="submit" ${running?'disabled':''}>Save Names</button></form></details>`;
}
function workPhotosHTML(work,running){
 if(!state.hosted)return '';
 if(state.photoSession?.id===work.id)return '<p class="input-note" role="status">Both photos are ready for this comic in this tab.</p><button type="button" class="btn text" id="clear-work-photos">Change photos</button>';
 if(running)return '<p class="input-note">Your selected photos are in use for this drawing job.</p>';
 return `<form id="work-photos" aria-label="Select photos for drawing"><p class="input-note">Use saved photos or choose new ones. If you saved the photos used for this comic, they are selected here when available.</p><label class="field">Your photo<input type="file" name="selfPhoto" accept="image/png,image/jpeg,image/webp" required></label><label class="field">Co-star photo<input type="file" name="opponentPhoto" accept="image/png,image/jpeg,image/webp" required></label>${photoNotice}${photoConsent}${storageChoice}</form>`;
}
function workPanel(work){
 const running=busy(work),count=Object.values(work.pages).filter(page=>page.versions?.length).length;
 const missing=plannedIndices().filter(i=>!work.pages[String(i)]?.versions?.length),allMissing=work.source.pages.length-count;
 const roles=work.experience==='episode-recast'?['female','male']:['male','female'];
 const cost=count=>['local-demo','hosted-beta'].includes(work.creditMode)?` · ${count*300} credits`:'';
 return `<section class="panel"><span class="eyebrow">YOUR CAST</span><h2>Your cast is ready. Let’s begin.</h2>${roles.map((role,i)=>`<div class="saved-character">${work.characters[role].photoUrl?`<img src="${E(work.characters[role].photoUrl)}" alt="${i===0?'First character':'Second character'} photo">`:''}<div><small>${work.experience==='episode-recast'?(i?'Your co-star':'You · The lead'):`Character ${i+1}`}</small><p>${E(work.characters[role].name)}</p></div></div>`).join('')}${characterNamesHTML(work,roles,running)}${progressPanel(work)}${workPhotosHTML(work,running)}<div class="actions vertical"><button class="btn primary wide" id="generate-missing" ${running?'disabled':''}>${running?'Drawing…':(work.pages[String(state.page)]?.versions?.length?'Redraw This Page':'Draw This Page')+cost(1)}</button>${missing.length>1?`<button class="btn wide" id="generate-route" ${running?'disabled':''}>Draw Chosen Path · ${missing.length} pages${cost(missing.length)}</button>`:''}${allMissing>0?`<button class="btn text wide" id="generate-all" ${running?'disabled':''}>Draw Remaining Story · ${allMissing} pages${cost(allMissing)}</button>`:''}<button class="btn wide" data-export="route" ${count?'':'disabled'}>Download This Path · ZIP</button><button class="btn wide" data-export="all" ${count?'':'disabled'}>Download All Drawn Branches · ZIP</button></div><p class="input-note">This path includes the pages you have read. All branches include every illustrated choice. Downloads never include your original photos.</p><a class="btn text" href="/stories/${E(work.episodeId||'cheap-ex')}">Read the Opening Again</a><button class="btn text danger" id="delete-work" ${running?'disabled':''}>Delete Comic</button></section>`;
}
function paginationHTML(){
 const work=state.work,total=work.source.routePageCount||work.source.pages.length;
 if(state.reader.enabled)return `<div class="pagination"><button class="btn" data-reader-back ${state.reader.history.length?'':'disabled'}>Back One Page</button><span>Page ${state.reader.history.length+1} of ${total}</span></div>`;
 return `<div class="pagination"><button class="btn" id="previous-page" ${state.page===0?'disabled':''}>Previous</button><span>Page ${state.page+1} of ${total}</span><button class="btn" id="next-page" ${state.page===total-1?'disabled':''}>Next</button></div>`;
}
function choicesHTML(){
 const reader=state.reader;if(!reader.enabled||!state.work.pages[String(state.page)]?.versions?.length)return '';
 const planned=state.work.selectedRoute?.[state.reader.history.length+1];
 return `<section class="reader-choices" aria-label="Story choices"><div class="reader-choice-heading"><strong>${reader.node.ending?'You’ve reached an ending.':'What will you do next?'}</strong><button class="btn text" data-reader-restart>Start Again</button></div><div class="reader-choice-grid">${reader.node.ending?(reader.node.replay||[]).map((entry,i)=>`<button class="btn" data-reader-replay="${i}">${E(entry.text)}</button>`).join(''):reader.node.choices.map((choice,i)=>`<button class="btn reader-choice ${choice.targetPageId===planned?'is-selected':''}" aria-pressed="${choice.targetPageId===planned}" data-reader-choice="${i}"><span>${choice.id}</span>${E(choice.text)}${choice.targetPageId===planned?'<small>Selected</small>':''}</button>`).join('')}</div></section>`;
}
function previewHTML(){
 const work=state.work,index=state.page,page=work.pages[String(index)],version=page?.versions?.[page.current];
 return `<div class="preview-toolbar">${paginationHTML()}<span class="pill neutral">My Comics</span></div><div class="canvas" tabindex="-1">${version?`<img class="comic-image" src="${E(version.url)}" alt="Your comic page ${state.reader.enabled?state.reader.history.length+1:index+1} · Click to enlarge" role="button" tabindex="0">`:`<section class="empty"><span class="eyebrow">YOUR NEXT PAGE</span><h2>${busy(work)?'Your next page is taking shape.':'See Yourself in the Story'}</h2><p>${busy(work)?'Drawing takes a little time. Your page will save automatically, ready for you to return.':'Select “Draw This Page” to begin. Use saved photos or choose new ones if needed.'}</p></section>`}</div>${choicesHTML()}${version?`<div class="preview-foot"><span>${version.nameRevision!==undefined&&version.nameRevision===(work.nameRevision||0)?'This page is saved automatically':(work.nameRevision?'Earlier character names · Redraw this page to update':'This page is saved automatically')}</span><div class="actions"><label class="sr-only" for="version">Image version</label><select class="version-select" id="version" ${busy(work)?'disabled':''}>${page.versions.map((v,i)=>`<option value="${i}" ${i===page.current?'selected':''}>Version ${i+1}</option>`).join('')}</select><a class="btn" href="${E(version.url)}" download="page-${index+1}.png">Download Page</a></div></div>`:''}`;
}
function renderWork(){
 const work=state.work;
 main.innerHTML=`<a class="back" href="#works">Back to My Comics</a><div class="page-heading editor-heading"><div><span class="eyebrow">A STORY STARRING YOU</span><h1>${E(work.title)}</h1><p>Your own comic · Every page saves automatically</p></div><span class="pill">My edition</span></div><div class="editor-grid"><section class="preview" id="preview" aria-label="My Comics">${previewHTML()}</section><aside class="inspector" aria-label="Cast and saved comic">${workPanel(work)}</aside></div>`;
 bindPreview();bindWork();
}
function bindPreview(){
 const navigate=operation=>{try{state.page=operation();renderWork();persistReading();$('.canvas').focus({preventScroll:true});$('#preview').scrollIntoView({block:'start'});}catch(error){notify(error.message);}};
 $('[data-reader-back]')?.addEventListener('click',()=>navigate(()=>state.reader.back()));
 $('[data-reader-restart]')?.addEventListener('click',()=>navigate(()=>state.reader.restart()));
 main.querySelectorAll('[data-reader-choice]').forEach(button=>button.onclick=()=>navigate(()=>state.reader.choose(Number(button.dataset.readerChoice))));
 main.querySelectorAll('[data-reader-replay]').forEach(button=>button.onclick=()=>navigate(()=>state.reader.replay(Number(button.dataset.readerReplay))));
 $('#previous-page')?.addEventListener('click',()=>navigate(()=>--state.page));
 $('#next-page')?.addEventListener('click',()=>navigate(()=>++state.page));
 $('#version')?.addEventListener('change',async event=>{try{state.work=await jsonPost(`/productions/${state.work.id}/pages/${state.page}`,{version:Number(event.target.value)},'PATCH');renderWork();notify('Image version saved.');}catch(error){notify(error.message);renderWork();}});
}
function bindWork(){
 const defaults=state.hidePhotoDefaults===state.work.id?{}:state.work.savedPhotos;
 setupPhotoLibrary($('#work-photos'),api,{defaults});
 async function generate(pages){
  const id=state.work.id,token=state.route;
  if(state.startingWork===id)return;
  state.startingWork=id;
  try{
   let photos=null;
   if(state.hosted){
    if(state.photoSession?.id===id)photos=state.photoSession;
    else{
     const form=$('#work-photos');if(!form?.reportValidity())return;
     photos={id,...await collectChoices(form,api,{active:()=>token===state.route})};
     if(token!==state.route)return;
     state.photoSession=photos;
    }
   }
   const namesForm=$('#character-names-form');
   if(namesForm){const names=Object.fromEntries(new FormData(namesForm));if(['male','female'].some(role=>names[role+'Name']?.trim()!==state.work.characters[role].name)){
    if(!namesForm.reportValidity())return;
    const updated=await jsonPost(`/productions/${id}/characters`,names,'PATCH');if(token!==state.route)return;state.work=updated;renderWork();
   }}
   const path=`/productions/${id}/generate`;const result=state.hosted?await api(path,photoJob(pages,photos)):await jsonPost(path,{...(pages?{pages}:{})});if(token!==state.route)return;state.work=result;state.hidePhotoDefaults=null;renderWork();schedulePoll();refreshAccount();}catch(error){if(token!==state.route)return;if(error.message.includes('saved photo is no longer available')){state.photoSession=null;renderWork();}notify(error.message);}finally{if(state.startingWork===id)state.startingWork=null;}
 }
 const namesForm=$('#character-names-form');
 if(namesForm)namesForm.onsubmit=async event=>{
  event.preventDefault();const button=namesForm.querySelector('button'),error=$('#character-names-error'),id=state.work.id,token=state.route;
  button.disabled=true;button.setAttribute('aria-busy','true');error.hidden=true;
  try{const result=await jsonPost(`/productions/${id}/characters`,Object.fromEntries(new FormData(namesForm)),'PATCH');if(token!==state.route)return;state.work=result;renderWork();notify('Names saved. New drawings will use them.');}
  catch(err){if(token===state.route){error.textContent=err.message;error.hidden=false;}}
  finally{button.disabled=false;button.removeAttribute('aria-busy');}
 };
 $('#clear-work-photos')?.addEventListener('click',()=>{state.photoSession=null;state.hidePhotoDefaults=state.work.id;renderWork();});
 $('#generate-missing').onclick=()=>generate([state.page]);
 $('#generate-route')?.addEventListener('click',()=>generate(plannedIndices().filter(i=>!state.work.pages[String(i)]?.versions?.length)));
 $('#generate-all')?.addEventListener('click',()=>generate(null));
 main.querySelectorAll('[data-export]').forEach(button=>button.onclick=async()=>{
  const work=state.work;button.disabled=true;
  try{await persistReading();await state.readingQueue;const response=await fetch(`/api/productions/${work.id}/download?scope=${button.dataset.export}`);if(!response.ok){const data=await response.json();throw new Error(data.error);}const url=URL.createObjectURL(await response.blob()),link=document.createElement('a');link.href=url;link.download=work.title+(button.dataset.export==='route'?'-this-path':'-all-drawn-branches')+'.zip';link.click();setTimeout(()=>URL.revokeObjectURL(url),10000);notify('Your comic ZIP is ready. Download starting.');}catch(error){notify(error.message);}finally{button.disabled=false;}
 });
 $('#delete-work').onclick=async()=>{if(!confirm('Delete this comic and every image version? Photos in Saved Photos will stay in your account.'))return;try{await api(`/productions/${state.work.id}`,{method:'DELETE'});if(state.photoSession?.id===state.work.id)state.photoSession=null;location.hash='#works';notify('Comic deleted.');}catch(error){notify(error.message);}};
}
function schedulePoll(){
 clearTimeout(state.timer);if(!state.work||!busy(state.work))return;
 const token=state.route,id=state.work.id;
 state.timer=setTimeout(async()=>{try{const work=await api('/productions/'+id);if(token!==state.route)return;const changed=JSON.stringify(work)!==JSON.stringify(state.work);state.work=work;if(changed)renderWork();if(!busy(work)){notify(work.job?.error||'Your comic is saved.');refreshAccount();}schedulePoll();}catch(error){if(token!==state.route)return;notify(error.message);state.timer=setTimeout(schedulePoll,5000);}},2500);
}
async function route(){
 const token=++state.route;clearTimeout(state.timer);state.photoURLs.forEach(URL.revokeObjectURL);state.photoURLs=[];state.work=null;state.reader=null;state.page=0;
 const physical=location.pathname.match(/^\/stories\/([a-z0-9-]+)\/?$/)?.[1];
 const legacy=location.hash.match(/^#episode\/([a-z0-9-]+)$/)?.[1];
 // Retain links shared before the clean public story URLs existed.
 if(legacy&&legacy!=='rain'){location.replace('/stories/'+legacy);return;}
 const hash=location.hash.slice(1);
 const opening=physical&&(!hash||hash==='comic-opening'||hash==='main');
 const [name,identity]=(opening?'episode/'+physical:(hash==='main'?'home':hash||'home')).split('/');
 const privateRoute=['cast','works','work','profile','coins'].includes(name);
 if(physical&&(privateRoute||['login','signup','recover','verify'].includes(name))){
  // The private single-page app remains on original root hash routes.
  // Do not reload or lose the choice the reader made on the story page.
  history.replaceState(null,'','/'+location.hash);
 }
 const retainPublicFirstView=state.firstRoute&&(name==='home'||opening)&&!!main.querySelector('h1');
 state.firstRoute=false;
 if((privateRoute||name==='verify')&&!state.authenticated){requestLogin();return;}
 if(state.user?.emailVerificationRequired&&(privateRoute||['login','signup','recover'].includes(name))){
  requestVerification(state,privateRoute?location.hash:state.afterVerification);return;
 }
 if(['new','demo','story'].includes(name)){location.replace('#episode');return;}
 document.querySelectorAll('[data-nav]').forEach(link=>{const active=link.dataset.nav===(['work','works'].includes(name)?'works':['episode','cast','stories'].includes(name)?'episode':name);link.classList.toggle('active',active);if(active)link.setAttribute('aria-current','page');else link.removeAttribute('aria-current');});
 if(!retainPublicFirstView)main.innerHTML='<div class="loading" role="status">Opening your story…</div>';
 try{
  const ctx={main,api,state,token,notify,refreshAccount,storyId:identity};
  if(['login','signup','recover'].includes(name)){if(state.authenticated&&name!=='recover'){location.replace('#works');return;}authView(ctx,name);}
  else if(name==='verify')await verificationView(ctx);
  else if(name==='episode')await episodeView(ctx);
  else if(name==='cast')await castingView(ctx);
  else if(name==='coins')await walletView(ctx);
  else if(name==='profile')await profileView(ctx);
  else if(name==='works')await gallery(token);
  else if(name==='work'&&identity){
   const work=await api('/productions/'+encodeURIComponent(identity));if(token!==state.route)return;state.work=work;state.reader=new BranchReader(work.source);
   if(work.reading?.route?.length){const indices=work.reading.route.map(id=>work.source.interaction?work.source.interaction.pageIds.indexOf(id):Number(id));if(indices.every(i=>Number.isInteger(i)&&i>=0&&i<work.source.pages.length)){state.reader.history=indices.slice(0,-1);state.reader.index=indices.at(-1);}}
   state.page=state.reader.index;renderWork();schedulePoll();persistReading();
  }else{await homeView(ctx);if(name==='stories'&&token===state.route){const heading=$('#choose-stories .mood-section-heading h2')||$('#catalog-title');heading.tabIndex=-1;heading.focus({preventScroll:true});$('#choose-stories').scrollIntoView({block:'start'});}}
 }catch(error){if(token!==state.route||(name!=='verify'&&location.hash==='#verify'&&state.user?.emailVerificationRequired))return;if(retainPublicFirstView){notify(error.message);return;}main.innerHTML=`<section class="empty" role="alert"><h2>Unable to Open This Page</h2><p>${E(error.message)}</p><div class="actions center-actions"><button class="btn primary" id="retry">Try Again</button><a class="btn" href="/">Back to Home</a></div></section>`;$('#retry').onclick=route;}
}
async function refreshAccount(accountValue){
 const member=state.authenticated&&!state.user?.emailVerificationRequired;
 $('#sign-in-link').hidden=!!member;$('.account-menu').hidden=!member;$('#nav-credit-link').hidden=!member;
 if(!member)return;
 try{const value=accountValue||await api('/account');$('#nav-balance').textContent=value.balance.toLocaleString('en-US');$('#nav-avatar').textContent=value.name.slice(0,1);$('#nav-name').textContent=value.name;$('#nav-email').textContent=state.user?.email||'';$('#nav-credit-link').title=value.balance.toLocaleString('en-US')+' credits';$('#nav-credit-link').setAttribute('aria-label',value.balance.toLocaleString('en-US')+' credits · View balance and history');}catch{}
}
setupImageViewer();
window.addEventListener('pagehide',()=>{state.photoSession=null;state.photoURLs.forEach(URL.revokeObjectURL);state.photoURLs=[];document.querySelectorAll('input[type=file]').forEach(input=>{input.value='';});document.querySelectorAll('.upload img').forEach(photo=>photo.remove());});
window.addEventListener('pageshow',event=>{if(event.persisted)route();});
$('#logout').onclick=logout;
document.addEventListener('click',event=>{if(event.target.closest('[data-logout]'))logout();});
window.addEventListener('hashchange',()=>{if(['#main','#comic-opening'].includes(location.hash))return;document.querySelector('.account-menu').open=false;route();window.scrollTo(0,0);});
document.addEventListener('click',event=>{const menu=document.querySelector('.account-menu');if(menu.open&&!menu.contains(event.target))menu.open=false;});
document.addEventListener('keydown',event=>{const menu=document.querySelector('.account-menu');if(event.key==='Escape'&&menu.open){menu.open=false;menu.querySelector('summary').focus();}});
api('/config').then(async config=>{Object.assign(state,config);document.querySelector('footer div span').textContent='Fictional stories';await refreshAccount();}).catch(error=>notify(error.message)).finally(route);
