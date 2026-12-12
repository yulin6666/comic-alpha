"""Private author-to-Player transport. Never packages visitor photos or editions."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import shutil
import tempfile
import zipfile
from PIL import Image
from branching import validate_interaction, validate_guide
from paths import data_root
import storage

MAX_ARCHIVE = 100 * 1024 * 1024
MAX_EXPANDED = 200 * 1024 * 1024


def clean_book(book):
    if not isinstance(book,dict): raise ValueError('Invalid story bundle format.')
    result = {key: book[key] for key in ('schemaVersion','title','style','language','pages',
              'interaction','guide','routePageCount','routePanelCount') if key in book}
    result = json.loads(json.dumps(result))
    if not isinstance(result.get('title'), str) or not 1 <= len(result['title']) <= 200:
        raise ValueError('The story needs a valid title.')
    pages = result.get('pages')
    if not isinstance(pages, list) or not 1 <= len(pages) <= 100:
        raise ValueError('The story must contain 1–100 pages.')
    cleaned = []
    for page in pages:
        if not isinstance(page, dict): raise ValueError('Invalid story page.')
        item = {key: page[key] for key in ('id','title','layoutDescription','scene','pageSlot','pageType','variant') if key in page}
        rows = page.get('rows')
        if not isinstance(rows, list) or not 1 <= len(rows) <= 20:
            raise ValueError('Each page needs 1–20 panel rows.')
        item['rows'] = []
        for row in rows:
            panels = row.get('panels') if isinstance(row, dict) else None
            if not isinstance(panels,list) or not 1 <= len(panels) <= 20:
                raise ValueError('Each row needs 1–20 panels.')
            if any(not isinstance(p,dict) or not isinstance(p.get('text'),str) or len(p['text'])>30000 for p in panels):
                raise ValueError('Invalid panel text.')
            height = row.get('height',180)
            if not isinstance(height,(str,int)) or len(str(height))>20:
                raise ValueError('Invalid panel row height.')
            item['rows'].append({'height':height,'panels':[{'text':p['text']} for p in panels]})
        cleaned.append(item)
    result['pages'] = cleaned
    result['originals'] = {str(i): f'page-{i+1}.png' for i in range(len(pages))}
    result['schemaVersion'] = 1
    validate_interaction(result.get('interaction'),cleaned)
    validate_guide(result.get('guide'))
    if len(json.dumps(result).encode()) > 4*1024*1024: raise ValueError('The story text is too large.')
    return result


def export_bundle(book, destination):
    clean = clean_book(book)
    # safe_file can only read the explicitly referenced originals of a storyboard.
    with zipfile.ZipFile(destination,'w',zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('storyboard.json',json.dumps(clean,ensure_ascii=False))
        for key, filename in clean['originals'].items():
            original = book.get('originals',{}).get(key)
            if not original: raise ValueError('Finish all original pages locally before exporting the story bundle.')
            archive.write(storage.safe_file('storyboards',book['id'],original),filename)


def import_bundle(stream):
    raw = stream.read(MAX_ARCHIVE+1)
    if len(raw)>MAX_ARCHIVE: raise ValueError('Story bundles must be 100 MB or smaller.')
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            infos=archive.infolist(); names=[i.filename for i in infos]
            if len(infos)>101 or len(set(names))!=len(names) or sum(i.file_size for i in infos)>MAX_EXPANDED:
                raise ValueError('The bundle is too large or contains duplicate files.')
            if 'storyboard.json' not in names or archive.getinfo('storyboard.json').file_size>4*1024*1024:
                raise ValueError('The bundle needs a valid storyboard.json file.')
            book=clean_book(json.loads(archive.read('storyboard.json')))
            allowed={'storyboard.json',*book['originals'].values()}
            if set(names)!=allowed or any((i.external_attr>>16)&0o170000==0o120000 for i in infos):
                raise ValueError('The bundle contains unrelated files or unsafe paths.')
            images={}
            for filename in book['originals'].values():
                if archive.getinfo(filename).file_size>12*1024*1024: raise ValueError('Each original image must be 12 MB or smaller.')
                content=archive.read(filename)
                with Image.open(io.BytesIO(content)) as image:
                    if image.format!='PNG' or min(image.size)<64 or image.width*image.height>30_000_000:
                        raise ValueError('Original images must be valid PNG files.')
                    image.verify()
                images[filename]=content
    except (zipfile.BadZipFile, OSError, json.JSONDecodeError, UnicodeDecodeError, Image.DecompressionBombError):
        raise ValueError('The story bundle is damaged or invalid.') from None
    digest=hashlib.sha256(json.dumps(book,sort_keys=True,ensure_ascii=False).encode())
    for filename,content in sorted(images.items()):
        digest.update(filename.encode());digest.update(content)
    identity='sb_'+digest.hexdigest()[:24]
    book.update(id=identity,createdAt=storage.now())
    root=data_root()/'storyboards';root.mkdir(parents=True,exist_ok=True)
    with storage.LOCK:
        directory=storage.folder('storyboards',identity)
        temporary=Path(tempfile.mkdtemp(prefix='.import-',dir=root))
        try:
            if not directory.exists():
                for filename,content in images.items(): (temporary/filename).write_bytes(content)
                storage.atomic_json(temporary/'storyboard.json',book)
                temporary.rename(directory)
            storage.atomic_json(data_root()/'player-featured.json',{'storyboardId':identity})
            # Importing one publication updates its slot, never the other stories.
            from story_details import STORIES
            slug=next((key for key,value in STORIES.items() if value['title']==book['title']),None)
            if slug:
                path=data_root()/'player-catalog.json'
                pins=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
                pins[slug]=identity
                storage.atomic_json(path,pins)
                if slug=='cheap-ex':storage.atomic_json(data_root()/'player-featured.json',{'storyboardId':identity})
        finally:
            if temporary.exists(): shutil.rmtree(temporary)
    return {'id':identity,'title':book['title'],'pageCount':len(book['pages'])}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Export local Studio material privately, or import it into Player data')
    parser.add_argument('action',choices=['export','import']);parser.add_argument('file',type=Path)
    from story_details import STORIES
    parser.add_argument('--story',choices=list(STORIES),help='Public story to export')
    args=parser.parse_args()
    if args.action=='export':
        from featured import book
        args.file.parent.mkdir(parents=True,exist_ok=True)
        export_bundle(book(args.story),args.file)
        print('Private episode bundle exported. Keep it out of Git.')
    else:
        with args.file.open('rb') as stream: print(import_bundle(stream))
