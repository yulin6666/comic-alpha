"""Public crawl controls for the primary brand domain, not account data."""
import os
import re
from xml.etree.ElementTree import Element, SubElement, tostring
from flask import Response, abort, request, render_template
import featured
from tenancy import hosted

ORIGIN = 'https://castmycomic.com'
GUIDE = '/how-it-works'
EXAMPLES = '/comic-examples'
PHOTOS = '/photo-guide'
IMAGE_NS = 'http://www.google.com/schemas/sitemap-image/1.1'

# Crawlers may retrieve public cards and art for rendering. JSON endpoints are
# marked noindex by the app; the media routes can still be indexed as images.
DIRECTIVES = """Disallow: /admin
Disallow: /auth/
Disallow: /access
Disallow: /login
Disallow: /register
Disallow: /api/
Allow: /api/config$
Allow: /api/catalog$
Allow: /api/episode$
Allow: /api/episode/pages/
Allow: /api/stories/
"""


def robots():
    text = 'User-agent: *\nDisallow: /\n'
    if hosted():
        # Repeated User-agent lines apply the same crawl rules to both.
        text = ('User-agent: *\nUser-agent: OAI-SearchBot\n' + DIRECTIVES
                + f'\nSitemap: {ORIGIN}/sitemap.xml\n')
    return Response(text, mimetype='text/plain')


def sitemap():
    root = Element('urlset', {'xmlns': 'http://www.sitemaps.org/schemas/sitemap/0.9'})
    if hosted():
        paths = ['/', GUIDE, EXAMPLES, PHOTOS]
        for path in paths:
            SubElement(SubElement(root, 'url'), 'loc').text = ORIGIN + path
        items = featured.public_catalog(include_openings=True)['items']
        if items:
            root.set('xmlns:image', IMAGE_NS)
        for item in items:
            node = SubElement(root, 'url')
            SubElement(node, 'loc').text = ORIGIN + item['href']
            for image in (item['openingImageUrl'], item['imageUrl']):
                SubElement(SubElement(node, 'image:image'), 'image:loc').text = ORIGIN + image
    return Response(tostring(root, encoding='utf-8', xml_declaration=True), mimetype='application/xml')


def guide():
    return render_template('public_guide.html', url=ORIGIN + GUIDE)


def indexnow_key(filename):
    key = os.getenv('PANELPLAY_INDEXNOW_KEY', '')
    if (not hosted() or not re.fullmatch(r'[a-f0-9]{32}', key)
            or filename != key + '.txt'
            or request.host.lower() != 'castmycomic.com'):
        abort(404)
    response = Response(key, mimetype='text/plain')
    response.headers['X-Robots-Tag'] = 'noindex'
    return response


def is_opening_media():
    return request.endpoint in {'episode_image', 'story_cover', 'story_opening_image'}
