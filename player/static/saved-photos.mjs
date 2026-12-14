import {photoRoles} from './photo-privacy.mjs';
const validId=id=>typeof id==='string'&&/^[a-f0-9]{32}$/.test(id);
const picture=id=>'/api/photos/'+encodeURIComponent(id)+'/image';
const el=(tag,text,cls)=>{const node=document.createElement(tag);if(text)node.textContent=text;if(cls)node.className=cls;return node;};
const displayDate=item=>new Date(item.savedAt).toLocaleDateString(undefined,{month:'short',day:'numeric',year:'numeric'});
function status(node,text){node.hidden=!text;node.textContent=text;}
export async function collectChoices(form,api,{active=()=>true}={}){
 const data=new FormData(form);
 const photos={};
 for(const role of photoRoles){
  const saved=data.get(role+'Id'),file=data.get(role);
  if(validId(saved))photos[role]=saved;
  else if(file instanceof Blob&&file.size)photos[role]=file;
  else throw new Error('Choose one photo for each character.');
  if(file instanceof Blob&&file.size>12*1024*1024)throw new Error('Each photo must be 12 MB or smaller.');
 }
 if(data.get('storageConsent')==='private-photo-library-v1'){
  for(const role of photoRoles){
   if(!active())throw new Error('Photo selection changed. Please try again.');
   if(typeof photos[role]==='string')continue;
   const body=new FormData();
   body.set('photo',photos[role]);
   body.set('photoConsent',data.get('photoConsent')||'');
   body.set('storageConsent','private-photo-library-v1');
   const {photo}=await api('/photos',{method:'POST',body});
   if(!validId(photo?.id))throw new Error('Unable to save this photo. Please try again.');
   photos[role]=photo.id;
   // Keep the selection if saving the other slot fails, so retry is safe.
   const field=form.elements[role+'Id'];
   if(field)field.value=photo.id;
  }
 }
 return photos;
}

export function setupPhotoLibrary(form,api,{defaults={}}={}){
 if(!form)return;
 const renderers=[];
 for(const role of photoRoles){
  const input=form.elements[role];
  if(!input)continue;
  const parent=input.closest('[data-photo-slot]')||input.closest('label')?.parentElement;
  if(!parent)continue;
  const location=input.closest('[data-photo-slot]')||input.closest('label');
  const box=el('div',null,'saved-photo-picker');
  const chosen=el('div',null,'saved-photo-selected');
  chosen.hidden=true;
  const image=el('img');
  image.alt=role==='selfPhoto'?'Selected saved lead photo':'Selected saved co-star photo';
  const clear=el('button','Use a different photo','btn text');clear.type='button';
  chosen.append(image,clear);
  const field=el('input');field.type='hidden';field.name=role+'Id';
  const details=el('details');
  const summary=el('summary','Choose from saved photos');
  const grid=el('div',null,'saved-photo-grid');
  const info=el('p','Checking for saved photos…','input-note');info.setAttribute('role','status');
  const manage=el('a','Manage saved photos');manage.href='#profile/saved-photos';
  details.append(summary,info,grid,manage);
  box.append(field,chosen,details);
  if(input.closest('[data-photo-slot]'))parent.append(box);else location.after(box);
  const upload=input.closest('label');
  const needsFile=input.required;
  function unset(){
   field.value='';chosen.hidden=true;image.removeAttribute('src');input.required=needsFile;
   upload?.removeAttribute('hidden');
  }
  function select(id){
   input.value='';input.dispatchEvent(new Event('panelplay:clear-upload'));input.setCustomValidity('');
   field.value=id;input.required=false;image.src=picture(id);chosen.hidden=false;
   if(upload)upload.hidden=true;
   details.open=false;
  }
  clear.onclick=()=>{unset();details.open=true;summary.focus();};
  input.addEventListener('change',()=>{if(input.files.length)unset();});
  renderers.push((items,error)=>{
   grid.replaceChildren();
   status(info,error||(!items.length?'You don’t have any saved photos yet.':''));
   for(const item of items.filter(item=>validId(item.id))){
    const button=el('button',null,'saved-photo-tile');button.type='button';
    const thumb=el('img');thumb.alt='';thumb.loading='lazy';thumb.src=picture(item.id);
    const label=displayDate(item);
    button.append(thumb,el('span',label));
    button.setAttribute('aria-label','Use photo saved '+label+' ('+(grid.children.length+1)+')');
    button.onclick=()=>select(item.id);
    grid.append(button);
   }
   if(!field.value&&!input.files.length&&items.some(item=>item.id===defaults?.[role]))select(defaults[role]);
  });
 }
 api('/photos').then(({items})=>{
  if(form.isConnected)renderers.forEach(run=>run(items||[]));
 }).catch(error=>{
  if(form.isConnected)renderers.forEach(run=>run([],error.message||'Could not load saved photos.'));
 });
}

export function buildPhotoSettings(main,api){
 const panel=el('section',null,'panel saved-photo-settings');
 panel.id='saved-photos';panel.tabIndex=-1;
 const help=el('p','Keep up to 12 private photos. Remove any photo to stop reusing it; finished comics are not changed.');
 const list=el('div',null,'saved-photo-grid');
 const message=el('p','Loading saved photos…','input-note');message.setAttribute('role','status');
 panel.append(el('h2','Saved Photos'),help,list,message);
 main.querySelector('.profile-grid > div')?.append(panel);
 const load=()=>api('/photos').then(({items})=>{
  if(!panel.isConnected)return;
  list.replaceChildren();
  status(message,items.length?'':'You don’t have any saved photos yet.');
  items.filter(item=>validId(item.id)).forEach((item,index)=>{
   const cell=el('div',null,'saved-photo-tile');
   const image=el('img');image.src=picture(item.id);image.alt='Saved photo '+(index+1);image.loading='lazy';
   const remove=el('button','Delete photo','btn text danger');remove.type='button';
   remove.setAttribute('aria-label','Delete saved photo '+(index+1));
   remove.onclick=async()=>{
    if(!confirm('Delete this photo from your account? You can still read your existing comics.'))return;
    remove.disabled=true;
    try{await api('/photos/'+encodeURIComponent(item.id),{method:'DELETE'});cell.remove();await load();status(message,'Saved photo deleted.');}
    catch(error){status(message,error.message);remove.disabled=false;}
   };
   cell.append(image,el('span',displayDate(item)),remove);list.append(cell);
  });
 }).catch(error=>{if(panel.isConnected)status(message,error.message);});
 load();
 return panel;
}
