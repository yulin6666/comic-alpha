"""Render only reader-facing catalog and free opening data, never private snapshots."""
from pathlib import Path
import re

from flask import abort, current_app, render_template

import featured
from story_details import STORIES
from search_discovery import ORIGIN, GUIDE as GUIDE_PATH, EXAMPLES, PHOTOS


def _meta(path, title, description, image, alt, schema):
    canonical = ORIGIN + path
    data = {'@context': 'https://schema.org', 'url': canonical,
            'inLanguage': 'en', 'description': description, **schema}
    if image:
        data['image'] = ORIGIN + image
    return dict(canonical=canonical, title=title, description=description, schema=data,
                image=data.get('image'), alt=alt,
                social=(ORIGIN + image.replace('-scene-cover-v2.webp', '-share-v1.jpg')
                        if image and image.endswith('-scene-cover-v2.webp') else None))


def _shell(metadata, template, **context):
    # Reuse the app chrome, not a parallel version of its controls. Never parse
    # reader data as template source or include account-specific information.
    shell = (Path(current_app.static_folder) / 'index.html').read_text(encoding='utf-8')
    head = render_template('search_head.html', **metadata)
    body = render_template(template, **context)
    shell, removed = re.subn(r'<meta name="description" content="[^"]*">', '', shell)
    shell, titles = re.subn(r'<title>[^<]*</title>', lambda _: head, shell)
    shell, mains = re.subn(r'(<main id="main" tabindex="-1">).*?</main>',
                           lambda match: match[1] + body + '</main>', shell, flags=re.S)
    if (removed, titles, mains) != (1, 1, 1):
        raise RuntimeError('Search rendering markers do not match the application shell')
    return shell.replace('Local preview · Fictional stories', 'Fictional stories')


def render_home():
    catalog = featured.public_catalog()
    items = catalog['items']
    groups = [dict(group, stories=[s for s in items if s['group'] == group['id']])
              for group in catalog['groups']]
    stories = [s for group in groups for s in group['stories']]
    hero = next((s for s in items if s['id'] == 'cheap-ex'), items[0] if items else None)
    listing = [{'@type':'ListItem', 'position':i, 'name':s['title'],
                'url':ORIGIN + '/stories/' + s['id']} for i,s in enumerate(stories, 1)]
    description = ('Read free interactive comic openings about friendship, marriage and breakups. '
                   'Choose your next move and use two photos to star in your own comic.')
    metadata = _meta('/', 'AI Comic Maker From Photos | Cast My Comic', description,
                     hero['imageUrl'] if hero else None, hero['title'] if hero else None,
                     {'@type':'WebSite', 'name':'Cast My Comic', 'alternateName':'PanelPlay',
                      'mainEntity':{'@type':'ItemList', 'itemListElement':listing}})
    return _shell(metadata, 'search_home.html', groups=groups, hero=hero, guide=GUIDE_PATH)


def render_story(slug):
    if slug not in STORIES:
        abort(404)
    episode = featured.public_episode(slug)
    if episode['id'] != slug:
        abort(404)
    title = episode['title']
    metadata = _meta('/stories/' + slug, title + ' | Cast My Comic', episode['description'],
                     STORIES[slug]['cover'], title + ' cover',
                     {'@type':'WebPage', 'name':title,
                      'mainEntity':{'@type':'CreativeWork', 'name':title + ' · Free opening',
                                    'isAccessibleForFree':True,
                                    'image':ORIGIN + episode['pages'][0]['imageUrl']}})
    return _shell(metadata, 'search_story.html', episode=episode, guide=GUIDE_PATH)


# Curated reading notes describe publicly visible turning points only.
EXAMPLE_NOTES = {
    'grocery-audit': ('Money and double standards',
        'A denied clinic reimbursement and a birthday deposit appear on the same page. '
        'Notice how the receipts turn an argument about spending into a choice about which evidence to bring forward.'),
    'promotion-dinner': ('Friendship and taking credit',
        'The folder with Zoe’s name is already on the table when she discovers Lila is stepping in. '
        'Watch the difference between what Lila tells the room and what she texted Zoe.'),
    'eighteen-days': ('A breakup with no do-over',
        'He arrives dressed for the wedding; she has already canceled it. '
        'The choice is how to answer him, not whether to undo the breakup.'),
}


def render_examples():
    catalog = {item['id']: item for item in featured.public_catalog()['items']}
    cards = []
    for slug, (theme, note) in EXAMPLE_NOTES.items():
        if slug not in catalog:
            continue
        episode = featured.public_episode(slug)
        cards.append(dict(catalog[slug], theme=theme, note=note,
                          choices=episode['choices'], intro=episode['description']))
    meta = _meta(EXAMPLES, 'Interactive Comic Examples You Can Try | Cast My Comic',
                 'Compare three free comic openings, see the decisions each scene sets up, and try a story before adding photos.',
                 cards[0]['imageUrl'] if cards else None, 'Grocery Audit comic cover',
                 {'@type':'CollectionPage', 'name':'Interactive comic examples',
                  'mainEntity':{'@type':'ItemList', 'itemListElement':[
                      {'@type':'ListItem', 'position':i, 'name':card['title'], 'url':ORIGIN+card['href']}
                      for i, card in enumerate(cards, 1)]}})
    return render_template('public_examples.html', **meta, cards=cards)


def render_photo_guide():
    meta = _meta(PHOTOS, 'Which Photos Work Best for an AI Comic? | Cast My Comic',
                 'Choose two clear portraits for an AI comic. Learn what to crop, how to avoid blurry faces, and when photos are sent for generation.',
                 None, None, {'@type':'WebPage', 'name':'Photo guide for casting an AI comic'})
    return render_template('public_photo_guide.html', **meta)
