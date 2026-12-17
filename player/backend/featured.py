"""Curated public stories. Private snapshots are never exposed as a library."""
import copy
import json
import os
from flask import abort
import storage
from branching import validate_interaction
from reading import validate_route
from generation import save
from paths import data_root
from tenancy import hosted
import presentation
import naming
import opening_lettering
import opening_redraw
from story_details import introduction, STORIES, GROUPS

EPISODE_ID='rain'
FEATURED_TITLE='My Cheap Ex Is About to Pay'

def story_id(source):
    return next((slug for slug,details in STORIES.items() if details['title']==source['title']),EPISODE_ID)


def selections():
    """Pin only approved, fully illustrated publications; newer drafts cannot replace them."""
    with storage.LOCK:
        path=data_root()/'player-catalog.json'
        pins=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        changed=False
        for slug,details in STORIES.items():
            if slug in pins:continue
            candidates=[item for item in storage.listing('storyboards') if item['title']==details['title']]
            for candidate in candidates:
                source=storage.load('storyboards',candidate['id'])
                if not all(str(i) in source.get('originals',{}) for i in range(len(source['pages']))):continue
                validate_interaction(source.get('interaction'),source['pages'])
                pins[slug]=source['id'];changed=True;break
        if changed:storage.atomic_json(path,pins)
        return pins


def book(identity=None):
    if identity and identity!=EPISODE_ID:
        if identity not in STORIES:abort(404)
        selected_id=selections().get(identity)
        if not selected_id:abort(404)
        selected=storage.load('storyboards',selected_id)
        if selected['title']!=STORIES[identity]['title']:abort(404)
        validate_interaction(selected.get('interaction'),selected['pages'])
        return selected
    configured=os.getenv('PANELPLAY_FEATURED_STORYBOARD')
    if not configured and 'cheap-ex' in selections():return book('cheap-ex')
    with storage.LOCK:
        selection=data_root()/'player-featured.json'
        if not configured and selection.exists():
            configured=json.loads(selection.read_text(encoding='utf-8')).get('storyboardId')
        if not configured:
            candidates=[storage.load('storyboards',item['id']) for item in storage.listing('storyboards') if item['title']==FEATURED_TITLE]
            selected=next((item for item in candidates if all(str(i) in item.get('originals',{}) for i in range(len(item['pages'])))),None)
            if selected is None:raise FileNotFoundError('This story is being prepared. Please come back soon.')
            configured=selected['id']
            storage.atomic_json(selection,{'storyboardId':configured})
    if configured:
        selected=storage.load('storyboards',configured)
    validate_interaction(selected.get('interaction'),selected['pages'])
    return selected


def page_ids(source):
    graph=source.get('interaction')
    return graph['pageIds'] if graph else [str(i) for i in range(len(source['pages']))]


def characters(source):
    intro=introduction(source['title'])
    if intro:
        lead,opponent=intro['characters']
        return {'self':{'name':lead['name'],'description':lead['role']},
                'opponent':{'name':opponent['name'],'description':opponent['role']}}
    # Preserve role bindings for explicitly selected legacy bundles.
    return {'self':{'name':'尹知夏','description':'The lead · Taking back her story'},
            'opponent':{'name':'约书亚','description':'Her co-star · An apology that came too late'}}


def public_catalog(*, include_openings=False):
    items=[]
    for slug in selections():
        if slug not in STORIES:continue
        source=book(slug);details=STORIES[slug]
        items.append({'id':slug,'title':source['title'],'category':details['category'],
                      'displayTitle':details.get('displayTitle',source['title']),'group':details.get('group','moving-on'),
                      'subtitle':details['subtitle'],'imageUrl':details.get('cover',f'/api/stories/{slug}/cover'),
                      'href':f'/stories/{slug}'})
        if include_openings:
            start=(source.get('interaction') or {}).get('startPageId') or page_ids(source)[0]
            items[-1]['openingImageUrl']=f'/api/stories/{slug}/pages/{start}/image'
    items.sort(key=lambda item:list(STORIES).index(item['id']))
    return {'items':items,'groups':copy.deepcopy(GROUPS)}



# A deliberately small, authored preview. It uses the public opening's premise,
# not the private branch assets or scripts. If the opening choices change, fall
# back to the standard flow instead of showing a mismatched consequence.
_PROMOTION_PREVIEW = {
    'A': ('Verify my invitation first.', 'Her name is still on the list.',
          'Zoe asks the coordinator to check the guest list. He turns the clipboard toward her: Zoe Vega. '
          'Then he looks from the list to Lila. “I was told you weren’t coming.”'),
    'B': ('Read her false cancellation first.', 'The text puts Lila on the spot.',
          'Zoe opens Lila’s text and shows the coordinator: “IT’S OFF. DON’T COME.” '
          'He reads the timestamp, then turns to Lila. “Why did you tell her the dinner was canceled?”'),
}


def opening_choice_preview(slug, choices):
    if slug != 'promotion-dinner' or len(choices) != len(_PROMOTION_PREVIEW):
        return {}
    if {choice['id']: choice['text'] for choice in choices} != {
        key: values[0] for key, values in _PROMOTION_PREVIEW.items()
    }:
        return {}
    return {key: {'title': values[1], 'text': values[2]} for key, values in _PROMOTION_PREVIEW.items()}


def public_episode(identity=None):
    source=book(identity);ids=page_ids(source);slug=story_id(source)
    graph=presentation.graph(source.get('interaction'))
    start=graph['startPageId'] if graph else ids[0]
    index=ids.index(start)
    choices=copy.deepcopy(graph['nodes'][start]['choices']) if graph else ([{'id':'A','text':'Continue the Story','targetPageId':ids[1]}] if len(ids)>1 else [])
    cast=characters(source)
    intro=introduction(source['title'])
    lettered=opening_lettering.edition(source,start,slug)
    preview=opening_choice_preview(slug, choices)
    return {'id':slug,'title':presentation.title(source['title']),'episodeNumber':1,
            'description':intro['teaser'] if intro else 'A rainy reunion. One devastating text. This time, you decide how the past ends.',
            'introduction':introduction(source['title']),
            'pageCount':source.get('routePageCount') or len(source['pages']),
            'startPageId':start,'choices':choices,
            'pages':[{'id':start,'title':'The Opening',
                      'imageUrl':f'/api/stories/{slug}/pages/{start}/image' if slug in STORIES else f'/api/episode/pages/{start}/image'}],
            'characters':{role:{**value,'name':presentation.label(value['name'])} for role,value in cast.items()},
            **({'openingDialogue':opening_lettering.transcript(lettered)} if lettered else {}),
            **({'choicePreview':preview} if preview else {})}


def image(identity,story=None,*,lettered=False):
    source=book(story);ids=page_ids(source)
    start=source.get('interaction',{}).get('startPageId',ids[0])
    if identity!=start:abort(404)
    filename=source.get('originals',{}).get(str(ids.index(identity)))
    if not filename:raise FileNotFoundError('This page is being prepared. Please come back soon.')
    original=storage.safe_file('storyboards',source['id'],filename)
    edition=opening_lettering.edition(source,identity,story_id(source)) if lettered else None
    if edition:
        return (opening_redraw.approved(edition,original)
                or opening_lettering.render(edition,original) or original)
    return original


def cast(form,files,story=None):
    if hosted():
        if form.get('photoConsent')!='v1':raise ValueError('Confirm your age and permission to use both photos.')
        if files:raise ValueError('Photos can only be sent when drawing. Refresh the page and try again.')
    source=book(story)
    try:route=json.loads(form.get('route','null'))
    except (ValueError,TypeError):raise ValueError('Choose your first move in the opening, then upload your character photos.') from None
    indices=validate_route(source,route)
    graph=source.get('interaction')
    if len(indices)<2 and len(source['pages'])>1:
        raise ValueError('Choose your first move in the opening, then upload your character photos.')
    # Personalisation starts at the opening; the first choice is planned, not read.
    route=route[:2]
    # Original script roles stay fixed; readers choose their edition's names and photos.
    cast=characters(source)
    male,female=naming.validate_pair(form.get('opponentName',cast['opponent']['name']),form.get('selfName',cast['self']['name']))
    if not naming.bindings_for(source) and (male,female)!=(cast['opponent']['name'],cast['self']['name']):
        raise ValueError('Character renaming is not available for this story yet.')
    work=storage.create_production(source['id'],source['title']+' · 我的版本',male,female,
                                   files.get('opponentPhoto'),files.get('selfPhoto'),source=source,template_only=hosted(),persist_photos=not hosted())
    with storage.LOCK:
        if naming.bindings_for(source):naming.set_names(work,male,female)
        work.update(experience='episode-recast',episodeId=story_id(source),creditMode='hosted-beta' if hosted() else 'local-demo',
                    selectedRoute=route,reading={'route':[route[0]]})
        save(work)
    return work
