"""Durable generation jobs; no provider secrets are written to manifests."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from urllib.parse import urlsplit
import json
import io
import os
from pathlib import Path
import re
import shutil
import uuid
import time
import logging
from PIL import Image, ImageDraw, ImageFont
import provider
import naming
import account
import limits
import ops_incidents
from tenancy import hosted, visitor, visitors, OWNER
from hosted_settings import image_settings
from paths import data_root, generated_image_path
from storage import LOCK, load, folder, now, listing, safe_file, save_production, photo_bytes
from provider_errors import provider_error_response

EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix='panelplay-image')
SIZES = {'1024x1536','1024x1024','1536x1024'}
PHOTO_REFERENCE_POLICY = 'photo-identity-v2'


def validate_settings(value):
    # Only the site owner's OpenAI configuration is accepted, in every mode.
    # Ignore historical browser credentials, providers, endpoints and models.
    settings=image_settings()
    if not settings['apiKey']:
        raise ValueError('Drawing is temporarily unavailable. Please contact the site owner.')
    if not settings['model'].strip() or len(settings['model'])>100:
        raise ValueError('Drawing is temporarily unavailable. Please contact the site owner.')
    if settings['size'] not in SIZES or settings['quality'] not in {'low','medium','high'}:
        raise ValueError('Drawing is temporarily unavailable. Please contact the site owner.')
    return settings


def save(manifest):
    manifest['updatedAt'] = now()
    save_production(manifest)


def _recover_current_visitor():
    for item in listing('productions'):
        with LOCK:
            manifest = load('productions',item['id'])
            if manifest['status'] in {'queued','generating'}:
                manifest['status'] = 'interrupted'
                manifest['job']['status'] = 'interrupted'
                manifest['job']['error'] = 'The service restarted. Completed pages are saved; you can continue drawing unfinished pages.'
                save(manifest)
                ops_incidents.record('generation_interrupted')
            if manifest['status']=='writing':
                manifest['status']='ready'
                manifest['textJob'].update(status='failed',error='The service restarted. Your original script is saved; you can try customization again.')
                save(manifest)
    account.recover()


def recover_jobs():
    if not hosted():_recover_current_visitor()
    for identity in visitors():
        with visitor(identity):_recover_current_visitor()
    if hosted():limits.recover()


def sketch(page, size):
    width,height = [int(x) for x in size.split('x')]
    image = Image.new('RGB',(width,height),'white')
    draw = ImageDraw.Draw(image)
    weights = [max(1,int(re.sub(r'[^0-9]','',str(row.get('height',180))) or '180')) for row in page['rows']]
    total = sum(weights)
    top=24
    for r,weight in zip(page['rows'],weights):
        bottom = top+(height-48)*weight/total
        count=len(r['panels'])
        for i,_ in enumerate(r['panels']):
            left=24+i*(width-48)/count
            right=24+(i+1)*(width-48)/count
            draw.rectangle((left+4,top+4,right-4,bottom-4), outline='#141b26',width=4)
        top=bottom
    return image


def build_prompt(manifest, index, *, photo_priority=False):
    source=manifest['source']
    male=manifest['characters']['male']['name']
    female=manifest['characters']['female']['name']
    branch_note='This is a branching story. Numbered adjacent pages can be alternate outcomes, not consecutive events. Render only this node. Choices are website controls; do not draw choice buttons into the comic.' if source.get('interaction') else ''
    casting=(f'Reference image 1 is the SELF / protagonist: {male}. Reference image 2 is the OPPONENT: {female}. Roles are not gender-specific; use the uploaded appearance and the named script roles, never assume male/female from storage keys.' if manifest.get('castingMode')=='self-opponent' else f'Reference image 1 is the MALE lead: {male}. Reference image 2 is the FEMALE lead: {female}.')
    if manifest.get('experience')=='episode-recast':
        casting=(f'Reference image 1 is the CO-STAR / opponent: {male}. Reference image 2 is the SELF / protagonist: {female}. '
                 'Both roles can be women. Roles are not gender-specific: follow the named script roles, pronouns and uploaded appearances. '
                 'Never infer a character’s gender from internal storage keys. Never swap the two photo identities.')
    reference_rule=('Only the first two images define the cast. Reference image 3 is a layout diagram, not a character design. '
                    'If a fourth image is supplied it is a previously personalized page, for costumes and scene continuity only. '
                    'There is no original-cast comic reference to imitate.' if photo_priority else
                    'Any following reference is an ORIGINAL page for scene/style only, or the preceding personalized page for continuity. '
                    'Original faces must never override the first two photos.')
    return f'''Create one finished, fully illustrated comic page from the exact storyboard below.
This is page {index+1} of {len(source['pages'])}. Preserve the story, every panel, the row/panel layout,
camera direction, actions, dialogue, captions, and reading order. Do not invent a different plot.
{branch_note}
{naming.instructions(manifest)}
CASTING — {casting}
Apply each photo's facial identity to its corresponding named role and their pronouns in the script.
Keep the two faces distinct. Match their recognisable facial features while adapting them into the comic style.
Identity consistency is required in EVERY panel, close-up, wide shot, flashback and time jump.
Preserve each photo's face shape, facial proportions, hairstyle/hairline, eyewear, apparent adult age and build.
Do not replace these people with idealized youthful actors, generic manga faces or the original cast.
Glasses and other distinctive identity features must remain consistent whenever the face is visible.
Replace any conflicting original hair colour, facial description or likeness of these two roles with the uploaded identities.
Appearance words in the storyboard, such as an original character's red hair, never override their assigned photo.
Keep the original storyboard's costumes, props, age-appropriate portrayal and scene actions.
Other characters keep their original identities; do not apply either photo to a supporting character.
Reference image 3 is a blank panel grid: copy its composition and row/panel counts precisely.
{reference_rule}
No photo may be pasted as a collage. Redraw the uploaded people as illustrated characters, keeping their likeness.
Art direction: {source.get('style','watercolor')}. Text language: {source.get('language','zh')}.
Render legible dialogue exactly as written, without adding editorial explanations. Use clean gutters,
readable faces, clear midtones and balanced lighting. Deliver only one complete comic page.
STORYBOARD:
{json.dumps(naming.page(manifest,index),ensure_ascii=False,indent=2)}'''


def reference_predecessor(manifest,index):
    graph=manifest['source'].get('interaction')
    if not graph:return index-1
    identity=graph['pageIds'][index]
    if identity==graph['startPageId']:return None
    for parent_index,parent_id in enumerate(graph['pageIds']):
        node=graph['nodes'][parent_id]
        if any(choice['targetPageId']==identity for choice in node['choices']) and manifest['pages'].get(str(parent_index),{}).get('versions'):
            return parent_index
    return None


def render_page(manifest,index,settings):
    directory=folder('productions',manifest['id'])
    grid=None
    try:
        if hosted():
            references=list(settings['_character_photos'])
            layout=io.BytesIO()
            sketch(manifest['source']['pages'][index],settings['size']).save(layout,format='PNG')
            references.append(layout.getvalue())
        else:
            grid=directory/f'.grid-{uuid.uuid4().hex}.png'
            references=[str(safe_file('productions',manifest['id'],manifest['characters'][role]['photo'])) for role in ('male','female')]
            sketch(manifest['source']['pages'][index],settings['size']).save(grid)
            references.append(str(grid))
        photo_priority=settings['provider']=='openai'
        original=None if photo_priority else manifest.get('originals',{}).get(str(index))
        if original:
            references.append(str(safe_file('productions',manifest['id'],original)))
        previous=manifest['pages'].get(str(reference_predecessor(manifest,index)),{})
        continuity=False
        if previous.get('versions'):
            version=previous['versions'][previous.get('current',len(previous['versions'])-1)]
            # Old outputs may contain the original actors; don't reintroduce them into a recast.
            if (version.get('nameRevision',0)==manifest.get('nameRevision',0)
                    and (not photo_priority or version.get('referencePolicy')==PHOTO_REFERENCE_POLICY)):
                references.append(str(safe_file('productions',manifest['id'],version['file'])))
                continuity=True
        prompt=build_prompt(manifest,index,photo_priority=photo_priority)
        if photo_priority and manifest.get('job',{}):
            with LOCK:
                current=load('productions',manifest['id'])
                if current.get('job',{}).get('id')==manifest['job'].get('id'):
                    current['job']['referenceAudit']={'policy':PHOTO_REFERENCE_POLICY,'status':'prepared','transport':'images.edit',
                        'imageCount':len(references),'characterPhotoCount':2,'layoutImageCount':1,
                        'originalComicCount':0,'continuityImageCount':int(continuity),
                        'apiHost':urlsplit(settings['baseUrl']).hostname,
                        'roles':['male','female']}
                    save(current)
        if settings['provider']=='codex':
            return provider.generate_codex_image_core(prompt, references, model=settings['model'],size=settings['size'],quality=settings['quality'],max_retries=1)
        if settings['provider']=='openai':
            return provider.generate_openai_image_core(prompt,references,api_key=settings['apiKey'],base_url=settings['baseUrl'],model=settings['model'],size=settings['size'],quality=settings['quality'],max_retries=1)
        return provider.generate_social_media_image_core(prompt,reference_img=references,google_api_key=settings['googleKey'],model=settings['model'],size=settings['size'],max_retries=1)
    finally:
        if grid is not None:grid.unlink(missing_ok=True)


def start(identity, body, photo_files=None, photo_form=None):
    settings=validate_settings(body)
    with LOCK:
        manifest=load('productions',identity)
        if manifest['status'] in {'queued','generating','writing'}:
            raise ValueError('This comic is already generating. Wait for the current task to finish.')
        count=len(manifest['source']['pages'])
        indices=body.get('pages')
        if indices is None:
            indices=[i for i in range(count) if not manifest['pages'].get(str(i),{}).get('versions')]
        if not isinstance(indices,list) or not indices or len(set(indices))!=len(indices) or any(type(i) is not int or not 0<=i<count for i in indices):
            raise ValueError('Choose the pages to generate.')
        selected = {}
        if hosted():
            import saved_photos
            roles = ('opponentPhoto', 'selfPhoto')
            if photo_files is None or any(key not in roles for key in photo_files):
                raise ValueError('Choose two photos before drawing.')
            references = []
            for role in roles:
                files = photo_files.getlist(role)
                saved = photo_form.getlist(role + 'Id') if photo_form is not None else []
                if len(files) + len(saved) != 1:
                    raise ValueError('Choose one photo per character before drawing.')
                if saved:
                    references.append(saved_photos.read_png(saved[0]))
                    selected[role] = saved[0]
                else:
                    references.append(photo_bytes(files[0]))
            settings['_character_photos'] = tuple(references)
        indices=sorted(indices)
        job={'id':uuid.uuid4().hex,'status':'queued','pages':indices,'completed':0,'total':len(indices),'error':None,'startedAt':now()}
        if hosted():job.update(photoConsentVersion='v1',photoConsentAt=now())
        charged=manifest.get('creditMode') in {'local-demo','hosted-beta'}
        previous=(manifest.get('job'),manifest['status'],manifest.get('settings'),manifest.get('savedPhotos'))
        admitted=False
        try:
            if hosted():
                credits=account.get()
                paid=limits.admit(job['id'],len(indices),owner=OWNER.get(),cost=len(indices)*account.PRICE,
                                  balance=credits['balance'],purchased=account.purchased_available(credits))
                admitted=True
            else:
                paid=None
            if charged:account.reserve(job['id'],identity,len(indices),manifest['title'],paid_credits=paid)
            if hosted():manifest['savedPhotos']=selected
            manifest['job']=job
            manifest['status']='queued'
            # Only non-secret settings are retained for reproducibility.
            manifest['settings']={key:settings[key] for key in ('provider','model','size','quality')}
            save(manifest)
            try:
                EXECUTOR.submit(copy_context().run,run,identity,job['id'],settings)
            except Exception:
                manifest.update(zip(('job','status','settings','savedPhotos'),previous))
                save(manifest)
                raise
        except Exception:
            if charged:account.settle(job['id'],0)
            if admitted:limits.finish(job['id'],undo=True)
            raise
    return manifest


def run(identity,job_id,settings):
    started=time.monotonic()
    completed=0
    try:
        with LOCK:
            manifest=load('productions',identity)
            if hosted():limits.mark_running(job_id)
            manifest['status']='generating'
            manifest['job']['status']='generating'
            save(manifest)
            indices=manifest['job']['pages'][:]
        for index in indices:
            with LOCK:
                manifest=load('productions',identity)
                manifest['job']['currentPage']=index+1
                save(manifest)
            result=render_page(manifest,index,settings)
            if not result:
                raise ValueError('The model returned no image. Please try again.')
            generated=generated_image_path(result)
            filename=f'page-{index+1}-{uuid.uuid4().hex[:12]}.png'
            destination=folder('productions',identity)/filename
            shutil.copyfile(generated,destination)
            generated.unlink(missing_ok=True)
            with LOCK:
                manifest=load('productions',identity)
                page=manifest['pages'].setdefault(str(index),{'versions':[],'current':0})
                audit=manifest['job'].get('referenceAudit')
                if audit:audit['status']='response_received'
                details={'referencePolicy':audit['policy'],'referenceAudit':dict(audit)} if audit else {}
                page['versions'].append({'file':filename,'createdAt':now(),'jobId':job_id,
                    'nameRevision':manifest.get('nameRevision',0),
                    'characterNames':{role:character['name'] for role,character in manifest['characters'].items()},
                    **manifest['settings'],**details})
                page['current']=len(page['versions'])-1
                manifest['job']['completed']+=1
                save(manifest)
                completed=manifest['job']['completed']
        with LOCK:
            manifest=load('productions',identity)
            manifest['status']='completed' if len(manifest['pages'])==len(manifest['source']['pages']) else 'partial'
            manifest['job'].update(status='completed',finishedAt=now(),elapsedSeconds=round(time.monotonic()-started,2))
            save(manifest)
            if manifest.get('creditMode') in {'local-demo','hosted-beta'}:account.settle(job_id,manifest['job']['completed'])
    except Exception as error:
        failure=provider_error_response(error)
        if isinstance(error,provider.ReferenceImageError):
            failure=({'error':str(error),'code':'reference_image_error'},400)
        message=failure[0]['error'] if failure else 'This page could not be generated. Completed pages are saved. Please try again later.'
        code=failure[0].get('code') if failure else 'generation_failed'
        if code != 'reference_image_error':
            ops_incidents.record('generation_provider' if code.startswith('provider_') else 'generation_error')
        if code in {'provider_auth','provider_configuration'}:
            message='The image service is not ready. Contact the site owner. Completed pages are saved; unfinished pages are refunded.'
        elif code not in {'provider_timeout','provider_quota','reference_image_error'}:
            message='This page could not be drawn. Try again later. Completed pages are saved; unfinished pages are refunded.'
        with LOCK:
            manifest=load('productions',identity)
            manifest['status']='failed'
            code=failure[0].get('code') if failure else 'generation_failed'
            elapsed=round(time.monotonic()-started,2)
            manifest['job'].update(status='failed',error=message,errorCode=code,errorType=type(error).__name__,elapsedSeconds=elapsed,finishedAt=now())
            save(manifest)
            if manifest.get('creditMode') in {'local-demo','hosted-beta'}:account.settle(job_id,manifest['job']['completed'])
            logging.getLogger(__name__).warning('Generation failed job=%s code=%s type=%s elapsed=%.2fs',job_id,code,type(error).__name__,elapsed)
    finally:
        settings.pop('_character_photos',None)
        if hosted():limits.finish(job_id,completed)
