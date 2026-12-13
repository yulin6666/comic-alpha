export const photoNotice = '<p class="input-note">We send both photos to OpenAI to draw your comic. A previous comic page may also be sent for visual continuity. We do not save your newly uploaded photos after the drawing job. Your finished pages stay private in My Comics until you delete them. <a href="/static/privacy.html" target="_blank" rel="noopener">Photo privacy and OpenAI retention</a></p>';
export const photoConsent = '<label class="input-note photo-consent"><input type="checkbox" name="photoConsent" value="v1" required> I am 18 or older, and every identifiable person in these photos is an adult who has agreed to this use.</label>';
export function photoJob(pages,photos){
 const body=new FormData();
 body.set('pages',JSON.stringify(pages??null));
 body.set('selfPhoto',photos.selfPhoto);
 body.set('opponentPhoto',photos.opponentPhoto);
 body.set('photoConsent','v1');
 return {method:'POST',body};
}
