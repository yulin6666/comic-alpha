/* Viewer-only state. Opening, zooming and closing never changes the reading route. */
export function setupImageViewer(){
 const dialog=document.querySelector('#lightbox'),image=document.querySelector('#lightbox-image'),viewport=document.querySelector('#viewer-viewport');
 const output=document.querySelector('#viewer-zoom');
 let zoom=100,origin=null,scrollY=0,pan=null;
 const fit=()=>{
  if(!image.naturalWidth)return;
  const width=viewport.clientWidth-32,height=viewport.clientHeight-32;
  const scale=Math.min(width/image.naturalWidth,height/image.naturalHeight,1);
  image.style.width=Math.max(1,image.naturalWidth*scale*zoom/100)+'px';
  output.value=zoom+'%';output.textContent=zoom+'%';
  viewport.classList.toggle('is-zoomed',zoom>100);
  document.querySelector('#viewer-zoom-out').disabled=zoom<=50;
  document.querySelector('#viewer-zoom-in').disabled=zoom>=300;
 };
 const change=value=>{
  const before=zoom;zoom=Math.min(300,Math.max(50,value));
  const x=viewport.scrollLeft+viewport.clientWidth/2,y=viewport.scrollTop+viewport.clientHeight/2;
  fit();viewport.scrollLeft=x*zoom/before-viewport.clientWidth/2;viewport.scrollTop=y*zoom/before-viewport.clientHeight/2;
 };
 const reset=()=>{zoom=100;fit();viewport.scrollTo(0,0);};
 const open=target=>{
  if(dialog.open)return;origin=target;scrollY=window.scrollY;zoom=100;
  image.alt=target.alt||'Enlarged comic page';image.src=target.currentSrc||target.src;
  image.onload=reset;dialog.showModal();document.body.classList.add('viewer-open');fit();
  document.querySelector('#close-lightbox').focus({preventScroll:true});
 };
 document.addEventListener('click',event=>{const target=event.target.closest('.comic-image,.episode-image');if(target)open(target);});
 document.addEventListener('keydown',event=>{
  if(event.target.matches?.('.comic-image,.episode-image')&&(event.key==='Enter'||event.key===' ')){event.preventDefault();open(event.target);}
 });
 document.querySelector('#close-lightbox').onclick=()=>dialog.close();
 dialog.addEventListener('click',event=>{if(event.target===dialog)dialog.close();});
 dialog.addEventListener('close',()=>{
  document.body.classList.remove('viewer-open');pan=null;viewport.classList.remove('is-panning');
  window.scrollTo({top:scrollY,behavior:'instant'});if(origin?.isConnected)origin.focus({preventScroll:true});
 });
 document.querySelector('#viewer-zoom-in').onclick=()=>change(zoom+25);
 document.querySelector('#viewer-zoom-out').onclick=()=>change(zoom-25);
 document.querySelector('#viewer-reset').onclick=reset;
 dialog.addEventListener('keydown',event=>{if(['+','=','-','0'].includes(event.key)){event.preventDefault();if(event.key==='0')reset();else change(zoom+(event.key==='-'?-25:25));}});
 viewport.addEventListener('pointerdown',event=>{
  if(zoom<=100||event.button!==0)return;pan={x:event.clientX,y:event.clientY,left:viewport.scrollLeft,top:viewport.scrollTop};
  viewport.setPointerCapture(event.pointerId);viewport.classList.add('is-panning');
 });
 viewport.addEventListener('pointermove',event=>{if(!pan)return;viewport.scrollLeft=pan.left+pan.x-event.clientX;viewport.scrollTop=pan.top+pan.y-event.clientY;});
 const stop=()=>{pan=null;viewport.classList.remove('is-panning');};
 viewport.addEventListener('pointerup',stop);viewport.addEventListener('pointercancel',stop);
 viewport.addEventListener('wheel',event=>{if(event.ctrlKey||event.metaKey){event.preventDefault();change(zoom+(event.deltaY<0?25:-25));}},{passive:false});
 window.addEventListener('resize',()=>{if(dialog.open)fit();});
 window.addEventListener('hashchange',()=>{if(dialog.open)dialog.close();});
}
