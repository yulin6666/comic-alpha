"""Publication-only lettering on the curated opening page.

The source artwork is embedded unchanged and shown in its original panel order.
Only the explicitly reviewed snapshot and its matching opening art are eligible.
"""
import base64
from functools import lru_cache
import hashlib
import gzip
from html import escape
import json
from pathlib import Path

BOOKS = json.loads(Path(__file__).with_name('opening_lettering.json').read_text(encoding='utf-8'))


def edition(source, page_id):
    value = BOOKS.get(source['id'])
    return value if value and value['pageId'] == page_id else None


def transcript(value):
    return [[{key: entry[key] for key in ('kind', 'speaker', 'text')} for entry in panel]
            for panel in value['panels']]


@lru_cache(maxsize=5)
def _render(snapshot, filename, mtime_ns, size):
    # The stamp is part of the cache key. Always check the full hash when loading
    # new asset bytes; never mix lettering made for one artwork with another.
    source = filename.read_bytes()
    value = BOOKS[snapshot]
    if hashlib.sha256(source).hexdigest() != value['artSha256']:
        return None

    width, height = value['size']
    y = 0
    markup = []
    for i, (start, stop, panel) in enumerate(zip(value['edges'], value['edges'][1:], value['panels'])):
        panel_height = stop - start
        # Use an SVG viewport rather than cropping or repainting the source.
        markup.append(f'<svg x="0" y="{y}" width="{width}" height="{panel_height}" '
                      f'viewBox="0 {start} {width} {panel_height}" overflow="hidden">'
                      '<use href="#source-art"/></svg>')
        y += panel_height
        panel = [line for line in panel if line.get('typeset', True)]
        if panel:
            y += 14
        for line in panel:
            kind = line['kind']
            caption = kind == 'caption'
            message = kind == 'message'
            label = line['speaker'] or ('Text message' if message else 'Narration' if caption else '')
            rows = line['lines']
            box_height = 37 + 58 * len(rows) + (42 if label else 0)
            x = 44 if caption or message or i % 2 == 0 else 80
            radius = 26 if not caption and not message else 12
            fill = '#fffef9' if not caption and not message else '#f5eacf' if caption else '#e3eaf0'
            markup.append(f'<rect x="{x}" y="{y}" width="900" height="{box_height}" rx="{radius}" '
                          f'fill="{fill}" stroke="#302727" stroke-width="3"/>')
            text_x = x + 24
            if label:
                markup.append(f'<text x="{text_x}" y="{y + 29}" font-family="Arial, Helvetica, sans-serif" font-size="27" font-weight="bold" fill="#514049">{escape(label)}</text>')
            baseline = y + (84 if label else 48)
            markup.append('<text font-family="Arial, Helvetica, sans-serif" font-size="48" fill="#1c1920">' + ''.join(f'<tspan x="{text_x}" y="{baseline+58*j}">'
                          f'{escape(row)}</tspan>' for j, row in enumerate(rows)) + '</text>')
            y += box_height + 9
        y += 15 if panel else 0

    art = base64.b64encode(source).decode('ascii')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{y}" viewBox="0 0 {width} {y}" '
            'role="img" aria-label="Comic opening with original dialogue">'
            '<title>Comic opening with original dialogue</title>'
            f'<defs><image id="source-art" width="{width}" height="{height}" href="data:image/png;base64,{art}"/></defs>'
            f'<rect width="{width}" height="{y}" fill="#eee7d9"/>'
            + ''.join(markup) + '</svg>').encode('utf-8')


def render(source, original):
    info = original.stat()
    return _render(source['id'], original, info.st_mtime_ns, info.st_size)


@lru_cache(maxsize=5)
def compressed(svg):
    return gzip.compress(svg,compresslevel=2,mtime=0)
