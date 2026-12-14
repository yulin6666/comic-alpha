#!/usr/bin/env python3
"""Send explicitly changed, live canonical pages; never send user work URLs."""
import argparse
import json
import os
import re
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from xml.etree import ElementTree

ORIGIN = 'https://castmycomic.com'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paths', nargs='+', help='Canonical paths published in this release')
    args = parser.parse_args()
    key = os.environ.get('PANELPLAY_INDEXNOW_KEY', '').strip()
    if not re.fullmatch(r'[a-f0-9]{32}', key):
        parser.error('Set PANELPLAY_INDEXNOW_KEY to the deployed key; do not paste it in chat or source.')
    for path in args.paths:
        if not re.fullmatch(r'/(?:how-it-works|comic-examples|photo-guide|stories/[a-z0-9-]+)?', path):
            parser.error('Use public canonical paths only.')
    key_url = f'{ORIGIN}/{key}.txt'
    with urlopen(key_url, timeout=15) as response:
        if response.geturl() != key_url or response.read(129).decode().strip() != key:
            parser.error('The published key did not match; check the release before submitting.')
    with urlopen(ORIGIN+'/sitemap.xml', timeout=15) as response:
        root = ElementTree.fromstring(response.read())
    live = {node.text for node in root.findall('./{*}url/{*}loc')}
    urls = sorted({ORIGIN+path for path in args.paths})
    if not set(urls) <= live:
        parser.error('At least one supplied path is not in the live sitemap.')
    request = Request('https://api.indexnow.org/indexnow',
        data=json.dumps({'host':'castmycomic.com', 'key':key, 'keyLocation':key_url, 'urlList':urls}).encode(),
        headers={'Content-Type':'application/json; charset=utf-8'},method='POST')
    try:
        with urlopen(request, timeout=20) as response:
            print(f'IndexNow HTTP {response.status}: {len(urls)} URLs; received, not indexed.')
    except HTTPError as err:
        parser.exit(1, f'IndexNow HTTP {err.code}; check verification or provider status before retrying.\n')


if __name__ == '__main__':
    main()
