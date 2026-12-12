import os
from pathlib import Path
from urllib.parse import urlsplit, unquote


def data_root():
    return Path(os.environ.get('PANELPLAY_DATA_DIR', Path(__file__).resolve().parents[2] / 'data')).expanduser().resolve()


def image_directory():
    return data_root() / '.generated'


def generated_image_path(url):
    path = unquote(urlsplit(url).path)
    if not path.startswith(('/backend/static/images/', '/static/images/')):
        raise ValueError('Invalid generated image URL')
    name = path.rsplit('/', 1)[-1]
    candidate = (image_directory() / name).resolve()
    if not name or candidate.parent != image_directory().resolve():
        raise ValueError('Invalid generated image path')
    return candidate
