const form=document.querySelector('#privacy-report-form');
const status=document.querySelector('#privacy-report-status');
form.addEventListener('submit',async event=>{
 event.preventDefault();
 const submit=form.querySelector('button');submit.disabled=true;status.textContent='Sending…';
 try{
  const config=await fetch('/api/config');
  if(!config.ok)throw new Error('Could not connect. Please try again.');
  const {csrfToken}=await config.json();
  const response=await fetch('/api/privacy/report',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrfToken},body:JSON.stringify(Object.fromEntries(new FormData(form)))});
  const data=await response.json();
  if(!response.ok)throw new Error(data.error||'Unable to send the report. Please try again.');
  status.textContent='Report received. Your reference: '+data.reference;
  form.reset();
 }catch(error){status.textContent=error.message;}
 finally{submit.disabled=false;}
});
