"""Request/job ownership. Curated storyboards are shared; visitor data is private."""
from contextlib import contextmanager
from contextvars import ContextVar
import os
import re
from paths import data_root

OWNER = ContextVar('panelplay_owner', default=None)
VISITOR_ID = re.compile(r'[a-f0-9]{32}')


def hosted():
    return os.getenv('PANELPLAY_MODE', 'local') == 'hosted'


def private_root():
    owner = OWNER.get()
    if not hosted() and owner in {None,'local'}:return data_root()
    if not isinstance(owner, str) or not VISITOR_ID.fullmatch(owner):
        raise RuntimeError('A hosted operation requires a visitor')
    return data_root() / 'visitors' / owner


@contextmanager
def visitor(identity):
    if not (identity=='local' and not hosted()) and not VISITOR_ID.fullmatch(identity):
        raise ValueError('Invalid visitor')
    token = OWNER.set(identity)
    try:
        yield
    finally:
        OWNER.reset(token)


def visitors():
    return sorted(p.name for p in (data_root() / 'visitors').glob('*')
                  if p.is_dir() and VISITOR_ID.fullmatch(p.name))
