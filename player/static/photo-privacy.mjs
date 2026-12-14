export const photoNotice = '<p class="input-note">We send the two selected photos to OpenAI to draw your comic. A previous page may also be sent for continuity. One-time uploads are not saved after the job. Photos you choose to save stay private in your account until you remove them. <a href="/static/privacy.html" target="_blank" rel="noopener">Photo privacy and OpenAI retention</a></p>';
export const photoConsent = '<label class="input-note photo-consent"><input type="checkbox" name="photoConsent" value="v1" required> I am 18 or older, and every identifiable person in these photos is an adult who has agreed to this use.</label>';
export const storageChoice = '<label class="input-note photo-consent"><input type="checkbox" name="storageConsent" value="private-photo-library-v1"> Save new photos privately to my account for future comics. Everyone pictured agreed to this storage. I can remove them when choosing photos.</label>';
export const photoRoles=['selfPhoto','opponentPhoto'];
export function photoJob(pages,photos){
 const body=new FormData();
 body.set('pages',JSON.stringify(pages??null));
 for(const role of photoRoles){
  const choice=photos[role];
  if(typeof choice==='string')body.set(role+'Id',choice);
  else if(choice instanceof Blob)body.set(role,choice);
 }
 body.set('photoConsent','v1');
 return {method:'POST',body};
}
