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
 let items=[];
 const sync=(error='',deletedId)=>renderers.forEach(render=>render(error,deletedId));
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
  details.append(summary,info,grid);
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
  let initialized=false;
  renderers.push((error,deletedId)=>{
   if(deletedId&&field.value===deletedId)unset();
   grid.replaceChildren();
   status(info,error||(!items.length?'You don’t have any saved photos yet.':''));
   for(const item of items.filter(item=>validId(item.id))){
    const button=el('button',null,'saved-photo-tile');button.type='button';
    const thumb=el('img');thumb.alt='';thumb.loading='lazy';thumb.src=picture(item.id);
    const label=displayDate(item);
    button.append(thumb,el('span',label));
    button.setAttribute('aria-label','Use photo saved '+label+' ('+(grid.children.length+1)+')');
    button.onclick=()=>select(item.id);
    const tile=el('div',null,'saved-photo-tile');
    button.className='saved-photo-use';
    const remove=el('button','×','saved-photo-delete');
    remove.type='button';remove.title='Delete saved photo';
    remove.setAttribute('aria-label','Delete saved photo '+(grid.children.length+1));
    remove.onclick=async()=>{
     if(!confirm('Delete this photo from your account? Your finished comics stay as they are.'))return;
     remove.disabled=true;
     try{
      await api('/photos/'+encodeURIComponent(item.id),{method:'DELETE'});
      items=items.filter(photo=>photo.id!==item.id);
      if(!form.isConnected)return;
      sync('',item.id);status(info,'Photo deleted.');summary.focus();
     }catch(error){status(info,error.message);remove.disabled=false;}
    };
    tile.append(button,remove);grid.append(tile);
   }
   if(!initialized&&!field.value&&!input.files.length&&items.some(item=>item.id===defaults?.[role]))select(defaults[role]);
   initialized=true;
  });
 }
 api('/photos').then(result=>{
  items=(result.items||[]).filter(item=>validId(item.id));
  if(form.isConnected)sync();
 }).catch(error=>{
  if(form.isConnected)sync(error.message||'Could not load saved photos.');
 });
}
