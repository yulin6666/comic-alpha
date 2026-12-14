"""Public crawl controls for the primary brand domain, not account data."""
from xml.etree.ElementTree import Element, SubElement, tostring
from flask import Response, request, render_template
import featured
from tenancy import hosted

ORIGIN = 'https://castmycomic.com'
GUIDE = '/how-it-works'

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
        paths = ['/', GUIDE, *('/stories/' + item['id'] for item in featured.public_catalog()['items'])]
        for path in paths:
            SubElement(SubElement(root, 'url'), 'loc').text = ORIGIN + path
    return Response(tostring(root, encoding='utf-8', xml_declaration=True), mimetype='application/xml')


def guide():
    return render_template('public_guide.html', url=ORIGIN + GUIDE)


def is_opening_media():
    return request.endpoint in {'episode_image', 'story_cover', 'story_opening_image'}
