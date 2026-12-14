"""Render only reader-facing catalog and free opening data, never private snapshots."""
from pathlib import Path
import re

from flask import abort, current_app, render_template

import featured
from story_details import STORIES
from search_discovery import ORIGIN, GUIDE as GUIDE_PATH


def _meta(path, title, description, image, alt, schema):
    canonical = ORIGIN + path
    data = {'@context': 'https://schema.org', 'url': canonical,
            'inLanguage': 'en', 'description': description, **schema}
    if image:
        data['image'] = ORIGIN + image
    return dict(canonical=canonical, title=title, description=description, schema=data,
                image=data.get('image'), alt=alt)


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
