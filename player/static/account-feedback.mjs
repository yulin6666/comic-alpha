export function addAccountFeedback({main,api}) {
  const section=document.createElement('section');
  section.className='panel password-panel';
  section.setAttribute('aria-labelledby','account-feedback-heading');
  section.innerHTML=`<h2 id="account-feedback-heading">Send Feedback</h2>
    <p>Tell us what went wrong or what would make your comics better. Only the site team can see this.</p>
    <form id="account-feedback-form">
      <label class="field">Topic<select name="category" required>
        <option value="suggestion">Suggestion</option><option value="comic">Comic or drawing</option>
        <option value="account">Sign-in or account</option><option value="billing">Purchase or credits</option>
        <option value="other">Other</option>
      </select></label>
      <label class="field">Your feedback<textarea name="details" rows="4" minlength="5" maxlength="1500" required aria-describedby="feedback-safety"></textarea></label>
      <p id="feedback-safety" class="hint">Don’t include passwords, payment card details or photos.</p>
      <button class="btn" type="submit">Send Feedback</button>
      <p role="status" tabindex="-1"></p>
    </form>`;
  const profile=main.querySelector('#profile-form');
  if (profile) profile.after(section); else main.append(section);
  const form=section.querySelector('form'), status=form.querySelector('[role=status]');
  const button=form.querySelector('button');
  let lastPayload='', requestId='';
  form.addEventListener('submit',async (event)=>{
    event.preventDefault();
    if (button.disabled) return;
    const category=form.elements.category.value, details=form.elements.details.value.trim();
    if (details.length<5) {
      status.textContent='Enter at least 5 characters.';
      form.elements.details.focus();
      return;
    }
    const payload=JSON.stringify([category,details]);
    if (payload!==lastPayload) { lastPayload=payload; requestId=crypto.randomUUID(); }
    button.disabled=true;
    status.textContent='Sending feedback…';
    try {
      await api('/feedback',{method:'POST',headers:{'Content-Type':'application/json'},
               body:JSON.stringify({category,details,requestId})});
      if (form.elements.details.value.trim()===details && form.elements.category.value===category) form.reset();
      requestId=lastPayload='';
      status.textContent='Feedback sent. Thanks for letting us know.';
      status.focus();
    } catch (error) {
      status.textContent=error.message||'Feedback could not be sent. Try again.';
      status.focus();
    } finally { button.disabled=false; }
  });
}
