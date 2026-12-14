"""Approved public P01 WebP releases; never used for casting or generation.

opening_renders/manifest.json v1 maps vetted catalog slugs under "renders"
to approved, model, scriptSha256, artSha256 and renderSha256. The first two
digests must match opening_lettering.json and the active script/art; the last
pins the exact approved WebP bytes. No paths are read from the manifest.
"""
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import io
import json
from pathlib import Path
import re

from PIL import Image

ROOT = Path(__file__).with_name('opening_renders')
MAX_BYTES = 12 * 1024 * 1024


@dataclass(frozen=True)
class Redraw:
    data: bytes


def _stamp(path):
    stat = path.stat()
    return stat.st_ino, stat.st_ctime_ns, stat.st_mtime_ns, stat.st_size


@lru_cache(maxsize=3)
def _load(original, original_stamp, art_hash, asset, asset_stamp, render_hash):
    # Cache only by pinned digests AND on-disk file identities. Serve the
    # validated in-memory bytes, not a second read of a potentially new file.
    if hashlib.sha256(original.read_bytes()).hexdigest() != art_hash:
        return None
    data = asset.read_bytes()
    if len(data) > MAX_BYTES or hashlib.sha256(data).hexdigest() != render_hash:
        return None
    with Image.open(io.BytesIO(data), formats=['WEBP']) as image:
        if (max(image.size) > 4096 or image.n_frames != 1
                or image.mode not in ('RGB', 'RGBA')):
            return None
        image.load()
    return Redraw(data)


def approved(edition, original):
    slug = edition['slug']
    if edition['pageId'] != 'P01' or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', slug):
        return None
    try:
        manifest = ROOT / 'manifest.json'
        if (ROOT.is_symlink() or not manifest.is_file() or manifest.is_symlink()
                or manifest.stat().st_size > 128 * 1024):
            return None
        release = json.loads(manifest.read_text(encoding='utf-8'))
        if type(release['version']) is not int or release['version'] != 1:
            return None
        item = release['renders'][slug]
        if (item['approved'] is not True or not isinstance(item['model'], str) or not item['model'].strip()
                or item['scriptSha256'] != edition['scriptSha256']
                or item['artSha256'] != edition['artSha256']
                or not re.fullmatch(r'[a-f0-9]{64}', item['renderSha256'])):
            return None
        asset = ROOT / (slug + '.webp')
        if not asset.is_file() or asset.is_symlink():
            return None
        stamp = _stamp(asset)
        if not 0 < stamp[-1] <= MAX_BYTES:
            return None
        return _load(original, _stamp(original), item['artSha256'], asset, stamp, item['renderSha256'])
    except (OSError, EOFError, ValueError, KeyError, TypeError, SyntaxError, RecursionError, Image.DecompressionBombError):
        # A missing or incomplete release must never take down an opening.
        return None
