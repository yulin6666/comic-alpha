"""Filesystem contract shared with Studio; all private data lives outside static/."""
import io
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from PIL import Image, ImageOps, UnidentifiedImageError
from paths import data_root
from tenancy import private_root, hosted
import presentation
import naming
from branching import validate_interaction, validate_guide

LOCK = threading.RLock()
ID_PATTERN = re.compile(r'(?:sb|pc)_[a-f0-9]{24}')
MAX_PHOTO_BYTES = 12 * 1024 * 1024


def now():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix='.save-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as output:
            json.dump(data, output, ensure_ascii=False, indent=2)
            output.flush()
            os.fsync(output.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def folder(kind, identity):
    prefix = 'sb_' if kind == 'storyboards' else 'pc_'
    if not ID_PATTERN.fullmatch(identity) or not identity.startswith(prefix):
        raise ValueError('Invalid comic ID.')
    if kind not in {'storyboards','productions'}:
        raise ValueError('Invalid data type.')
    base = ((data_root() if kind == 'storyboards' else private_root()) / kind).resolve()
    result = (base / identity).resolve()
    if result.parent != base:
        raise ValueError('Invalid data directory.')
    return result


def _load_record(kind, identity):
    path = folder(kind, identity) / ('storyboard.json' if kind == 'storyboards' else 'manifest.json')
    if not path.is_file():
        raise FileNotFoundError('This story or comic could not be found.')
    return json.loads(path.read_text(encoding='utf-8'))


def load(kind, identity):
    record = _load_record(kind, identity)
    if kind == 'productions' and 'templateId' in record:
        # Cast pins the immutable storyboard ID, never the mutable catalog slot.
        record['source'] = _load_record('storyboards', record['templateId'])
        record['originals'] = {}
    return record


def _production_record(manifest):
    if 'templateId' not in manifest:
        return manifest
    return {key: value for key, value in manifest.items() if key not in {'source', 'originals'}}


def save_production(manifest):
    atomic_json(folder('productions', manifest['id']) / 'manifest.json', _production_record(manifest))


def listing(kind):
    base = (data_root() if kind == 'storyboards' else private_root()) / kind
    filename = 'storyboard.json' if kind == 'storyboards' else 'manifest.json'
    result = []
    for path in base.glob('*/' + filename):
        if not ID_PATTERN.fullmatch(path.parent.name):
            continue
        try:
            item = load(kind, path.parent.name)
            result.append(summary(kind, item))
        except (OSError, ValueError):
            continue
    return sorted(result, key=lambda item: item.get('updatedAt', item.get('createdAt', '')), reverse=True)


def file_url(kind, identity, filename):
    return f'/api/{kind}/{identity}/files/{filename}'


def summary(kind, item):
    first = None
    if kind == 'storyboards':
        first = item.get('originals', {}).get('0')
        pages = item['pages']
    else:
        pages = item['source']['pages']
        first_page = item.get('pages', {}).get('0', {})
        versions = first_page.get('versions', [])
        if versions:
            first = versions[first_page.get('current', len(versions)-1)]['file']
        first = first or item.get('originals', {}).get('0')
    return {'id':item['id'], 'title':presentation.title(item['title']), 'pageCount':len(pages),
            'scenario':item.get('scenario'), 'reading':item.get('reading'),
            'routePageCount':item.get('source',item).get('routePageCount'),
            'createdAt':item['createdAt'], 'updatedAt':item.get('updatedAt',item['createdAt']),
            'style':item.get('style', item.get('source', {}).get('style', '')),
            'thumbnail':file_url(kind,item['id'],first) if first else None,
            'status':item.get('status','ready'),
            'completedPages':sum(bool(p.get('versions')) for p in item.get('pages',{}).values()) if kind != 'storyboards' else 0}


def normalize_photo(upload, destination):
    if not upload:
        raise ValueError('Upload a separate photo for each character.')
    raw = upload.stream.read(MAX_PHOTO_BYTES + 1)
    if len(raw) > MAX_PHOTO_BYTES:
        raise ValueError('Each photo must be 12 MB or smaller.')
    try:
        with Image.open(io.BytesIO(raw)) as image:
            if image.width * image.height > 30_000_000 or min(image.size) < 64:
                raise ValueError('Photos must be at least 64×64 pixels and no more than 30 megapixels.')
            image = ImageOps.exif_transpose(image)
            image.thumbnail((1536,1536), Image.Resampling.LANCZOS)
            image.convert('RGB').save(destination, format='PNG')
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValueError('Upload a valid JPG, PNG or WebP photo.') from None


def photo_bytes(upload):
    result = io.BytesIO()
    normalize_photo(upload, result)
    return result.getvalue()


def create_production(book_id, title, male_name, female_name, male, female, *, source=None, scenario=None, template_only=False, persist_photos=True):
    book = source if source is not None else load('storyboards', book_id)
    validate_interaction(book.get('interaction'),book['pages'])
    validate_guide(book.get('guide'))
    if template_only:
        if scenario is not None or not book_id or book.get('id') != book_id:
            raise ValueError('An indexed comic needs an existing story template.')
        if not (folder('storyboards', book_id) / 'storyboard.json').is_file():
            raise FileNotFoundError('This story template could not be found.')
    for name in (male_name, female_name):
        if not name or len(name) > 100:
            raise ValueError('Enter both character names, up to 100 characters each.')
    if male_name.casefold() == female_name.casefold():
        raise ValueError('Use different names for the two characters.')
    identity = 'pc_' + uuid.uuid4().hex[:24]
    root = private_root() / 'productions'
    if hosted() and len(listing('productions')) >= 20:
        raise ValueError('Your beta workspace can hold up to 20 comics. Delete a comic before creating another.')
    root.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix='.new-', dir=root))
    try:
        characters = {'male':{'name':male_name}, 'female':{'name':female_name}}
        if persist_photos:
            for role, upload in (('male', male), ('female', female)):
                filename = role + '.png'
                normalize_photo(upload, temporary / filename)
                characters[role]['photo'] = filename
        originals = {}
        if not template_only:
            for key, filename in book.get('originals', {}).items():
                template_image = safe_file('storyboards', book_id, filename)
                name = f'original-{int(key)+1}.png'
                shutil.copyfile(template_image, temporary/name)
                originals[key] = name
        manifest = {'schemaVersion':2 if template_only else 1, 'id':identity, 'title':(title or book['title'])[:200],
                    'source':book, 'createdAt':now(), 'updatedAt':now(), 'status':'ready',
                    'characters':characters,
                    'originals':originals, 'pages':{}, 'job':None}
        if template_only:
            manifest['templateId'] = book_id
        if scenario:
            manifest.update(scenario=scenario,creditMode='local-demo',castingMode='self-opponent')
        atomic_json(temporary/'manifest.json', _production_record(manifest))
        temporary.rename(folder('productions',identity))
        return manifest
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)


def safe_file(kind, identity, filename):
    directory = folder(kind, identity)
    if Path(filename).name != filename:
        raise ValueError('Invalid file path.')
    path = (directory / filename).resolve()
    if path.parent != directory or not path.is_file():
        raise FileNotFoundError('File not found.')
    manifest = _load_record(kind,identity)
    allowed = set(manifest.get('originals',{}).values())
    if kind == 'productions':
        if not hosted():
            allowed.update(c['photo'] for c in manifest['characters'].values() if c.get('photo'))
        allowed.update(v['file'] for page in manifest['pages'].values() for v in page['versions'])
    if filename not in allowed:
        raise FileNotFoundError('File not found.')
    return path


def reader_source(source):
    """Reader controls need routing metadata, never private drawing prompts or drafts."""
    result={'schemaVersion':source.get('schemaVersion',1),'title':presentation.title(source['title']),
            'pages':[{'title':page.get('title',f'Page {i+1}')} for i,page in enumerate(source['pages'])]}
    if source.get('routePageCount'):result['routePageCount']=source['routePageCount']
    if source.get('interaction'):result['interaction']=presentation.graph(source['interaction'])
    return result


def public_manifest(manifest):
    result = json.loads(json.dumps(manifest))
    identity = result['id']
    result['title']=presentation.title(result['title'])
    result['source']=reader_source(manifest['source'])
    result.pop('templateId',None)
    result['canRenameCharacters']=naming.available(manifest)
    result.pop('nameBindings',None)
    result.pop('settings',None)
    for character in result['characters'].values():
        character['name']=presentation.label(character['name'])
        if not hosted() and character.get('photo'):
            character['photoUrl'] = file_url('productions',identity,character['photo'])
        elif hosted():
            character.pop('photo',None)
    if result.get('job') and result['job'].get('error'):
        result['job']['error']=presentation.job_error(result['job']['error'],result['job'].get('errorCode'))
    if result.get('textJob') and result['textJob'].get('error'):
        result['textJob']['error']=presentation.job_error(result['textJob']['error'])
    result['originalUrls'] = {key:file_url('productions',identity,value) for key,value in result['originals'].items()}
    for page in result['pages'].values():
        for version in page['versions']:
            version['url'] = file_url('productions',identity,version['file'])
            for key in ('provider','model','size','quality','referenceAudit'):version.pop(key,None)
    return result
