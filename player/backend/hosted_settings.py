"""Server-owned settings for the private hosted beta, never supplied by a browser."""
import os
from pathlib import Path
from urllib.parse import urlsplit
from paths import data_root
from dotenv import load_dotenv
from flask import has_request_context, request

# Railway variables take precedence. Local owner-only file is never served.
load_dotenv(Path(__file__).resolve().parents[1]/'.env.openai',override=False)


def integer(name, default, minimum=0, maximum=1000000):
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        raise ValueError(f'{name} must be an integer') from None
    if not minimum <= value <= maximum:
        raise ValueError(f'{name} must be between {minimum} and {maximum}')
    return value


def welcome_credits():
    return integer('PANELPLAY_WELCOME_CREDITS', 600)


def public_url():
    return (os.getenv('PANELPLAY_PUBLIC_URL') or
            ('https://' + os.environ['RAILWAY_PUBLIC_DOMAIN'] if os.getenv('RAILWAY_PUBLIC_DOMAIN') else '')).rstrip('/')


def _extra_origins(variable):
    values=tuple(v.strip().rstrip('/') for v in os.getenv(variable,'').split(',') if v.strip())
    for value in values:
        parsed=urlsplit(value)
        if (parsed.scheme!='https' or not parsed.hostname or parsed.path or parsed.query or parsed.fragment
                or parsed.username is not None or parsed.password is not None or parsed.port is not None
                or parsed.netloc!=parsed.hostname):
            raise ValueError(f'{variable} accepts comma-separated HTTPS origins without paths or ports.')
    return values


def allowed_origins():
    return (public_url(),*_extra_origins('PANELPLAY_ADDITIONAL_ORIGINS'))


def request_public_url():
    if has_request_context():
        for origin in allowed_origins():
            if request.host==urlsplit(origin).netloc:
                return origin
    return public_url()


def google_origins():
    return (public_url(),*_extra_origins('PANELPLAY_GOOGLE_ADDITIONAL_ORIGINS'))


def image_settings():
    return {'provider': 'openai', 'apiKey': os.getenv('OPENAI_API_KEY', ''), 'googleKey': '',
            'baseUrl': 'https://api.openai.com/v1',
            'model': os.getenv('PANELPLAY_IMAGE_MODEL', 'gpt-image-2'),
            'size': os.getenv('PANELPLAY_IMAGE_SIZE', '1024x1536'),
            'quality': os.getenv('PANELPLAY_IMAGE_QUALITY', 'medium')}


def validate():
    for key, length in [('PANELPLAY_SESSION_SECRET', 32), ('PANELPLAY_ADMIN_PASSWORD', 16)]:
        if len(os.getenv(key, '')) < length:
            raise ValueError(f'{key} must contain at least {length} characters')
    if os.getenv('PANELPLAY_ACCESS_PASSWORD') == os.environ['PANELPLAY_ADMIN_PASSWORD']:
        raise ValueError('Use different visitor and admin passwords')
    url = urlsplit(public_url())
    if url.path or url.query or url.fragment or url.username or not url.netloc:
        raise ValueError('Set PANELPLAY_PUBLIC_URL to the site origin, e.g. https://example.up.railway.app')
    local_http = url.scheme == 'http' and url.hostname in {'localhost', '127.0.0.1', '::1'}
    if url.scheme != 'https' and not local_http:
        raise ValueError('Hosted deployment requires HTTPS (localhost HTTP is allowed for preview)')
    if not set(google_origins()).issubset(allowed_origins()):
        raise ValueError('Google origins must also be configured as allowed website origins.')
    settings = image_settings()
    if not settings['apiKey']:
        raise ValueError('Set OPENAI_API_KEY on the server')
    if not settings['model'] or len(settings['model']) > 100:
        raise ValueError('Invalid PANELPLAY_IMAGE_MODEL')
    if settings['size'] not in {'1024x1536', '1024x1024', '1536x1024'} or settings['quality'] not in {'low', 'medium', 'high'}:
        raise ValueError('Invalid hosted image size or quality')
    welcome_credits()
    integer('PANELPLAY_DAILY_PAGE_LIMIT', 30, 1, 10000)
    integer('PANELPLAY_FREE_DAILY_PAGE_LIMIT', 6, 0, 10000)
    integer('PANELPLAY_MAX_PENDING_JOBS', 8, 1, 100)
    mount = os.getenv('RAILWAY_VOLUME_MOUNT_PATH')
    if os.getenv('RAILWAY_ENVIRONMENT_ID') and (not mount or data_root() != Path(mount).resolve()):
        raise ValueError('Attach a Railway Volume and set PANELPLAY_DATA_DIR to its mount path')
