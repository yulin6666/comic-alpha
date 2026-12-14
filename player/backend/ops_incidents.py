"""Bounded operational counters, no per-request or per-person records."""
import logging
import sqlite3
import time

from paths import data_root
from tenancy import hosted

KINDS = frozenset({
    'request_5xx', 'generation_error', 'generation_provider', 'generation_interrupted',
    'action_email', 'action_google', 'action_stripe',
})
LOG = logging.getLogger(__name__)


def record(kind):
    if not hosted() or kind not in KINDS:
        return
    minute = int(time.time()) // 60
    try:
        path = data_root() / 'ops-incidents.sqlite'
        # Separate from the auth store; no auth, work, queue, or credit
        # transaction depends on telemetry availability.
        with sqlite3.connect(path, timeout=0.15) as db:
            db.execute('''CREATE TABLE IF NOT EXISTS incidents(
                kind TEXT PRIMARY KEY, total INTEGER NOT NULL, last_minute INTEGER NOT NULL)''')
            db.execute('''INSERT INTO incidents VALUES (?, 1, ?)
                ON CONFLICT(kind) DO UPDATE SET total=total+1, last_minute=excluded.last_minute''',
                (kind, minute))
    except (OSError, sqlite3.Error):
        LOG.warning('Could not persist operational incident counter.')


def snapshot():
    path = data_root() / 'ops-incidents.sqlite'
    if not path.is_file():
        return {}
    try:
        with sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=0.15) as db:
            rows = db.execute('SELECT kind,total,last_minute FROM incidents').fetchall()
            return {kind:{'total':total,'lastMinute':last_minute}
                    for kind,total,last_minute in rows if kind in KINDS}
    except (OSError, sqlite3.Error):
        return None
