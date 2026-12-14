"""Opt-in, account-scoped portraits, separate from comics and workspace recovery."""
import hashlib
import io
import os
from pathlib import Path
import re
import shutil
import tempfile
from datetime import datetime, timezone

from flask import abort
from PIL import Image, ImageOps, UnidentifiedImageError
from paths import data_root
from storage import LOCK, MAX_PHOTO_BYTES

ID = re.compile(r'[a-f0-9]{32}')
LIMIT = 12
SAVE_CONSENT = 'private-photo-library-v1'
MIN_FREE_BYTES = 256 * 1024 * 1024


def root():
    from auth import current_user
    user = current_user()
    if not user or not ID.fullmatch(user['id']):
        abort(401)
    return data_root() / 'saved-portraits' / user['id']


def file_entry(path):
    return {
        'id': path.stem,
        'savedAt': datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
    }


def entries():
    with LOCK:
        return [file_entry(path) for path in sorted(
            (path for path in root().glob('*.jpg') if ID.fullmatch(path.stem) and path.is_file()),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )]


def path_for(identity):
    if not isinstance(identity, str) or not ID.fullmatch(identity):
        abort(404, description='This saved photo is no longer available. Choose another photo.')
    path = root() / (identity + '.jpg')
    if not path.is_file():
        abort(404, description='This saved photo is no longer available. Choose another photo.')
    return path


def jpeg(upload):
    if not upload:
        raise ValueError('Choose a photo to save.')
    raw = upload.stream.read(MAX_PHOTO_BYTES + 1)
    if len(raw) > MAX_PHOTO_BYTES:
        raise ValueError('Each photo must be 12 MB or smaller.')
    try:
        with Image.open(io.BytesIO(raw), formats=['JPEG', 'PNG', 'WEBP']) as image:
            if min(image.size) < 64 or image.width * image.height > 30_000_000:
                raise ValueError('Photos must be at least 64×64 pixels and no more than 30 megapixels.')
            image = ImageOps.exif_transpose(image)
            image.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
            result = io.BytesIO()
            # A new JPEG carries no original EXIF, name, GPS, ICC or timestamps.
            # Flatten transparent uploads onto a light background instead of black.
            rgb = Image.new('RGB', image.size, (245, 245, 245))
            if 'A' in image.getbands() or 'transparency' in image.info:
                oriented = image.convert('RGBA')
                rgb.paste(oriented, mask=oriented.getchannel('A'))
            else:
                rgb.paste(image.convert('RGB'))
            rgb.save(result, 'JPEG', quality=87, optimize=True)
            return result.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValueError('Upload a valid JPG, PNG or WebP photo.') from None


def save(upload):
    directory = root()
    contents = jpeg(upload)
    identity = hashlib.sha256(directory.name.encode() + b'\0' + contents).hexdigest()[:32]
    with LOCK:
        path = directory / (identity + '.jpg')
        if path.is_file():
            return file_entry(path)
        if len(entries()) >= LIMIT:
            abort(409, description='You have 12 saved photos. Remove one in Account or use this upload once without saving.')
        if shutil.disk_usage(data_root()).free < MIN_FREE_BYTES:
            abort(503, description='Photo storage is temporarily full. You can still use a new photo without saving it.')
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=directory, prefix='.photo-', delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(contents)
                handle.flush()
                os.fsync(handle.fileno())
            temporary.replace(path)
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)
        return file_entry(path)


def read_png(identity):
    # The provider's existing in-memory reference path expects PNG bytes.
    with LOCK, Image.open(path_for(identity), formats=['JPEG']) as image:
        result = io.BytesIO()
        image.save(result, 'PNG')
        return result.getvalue()


def remove(identity):
    with LOCK:
        path_for(identity).unlink()
