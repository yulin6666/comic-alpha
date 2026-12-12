"""Persistent admission caps for a single-process hosted beta."""
import json
from datetime import datetime, timezone
from paths import data_root
from storage import LOCK, atomic_json
from hosted_settings import integer


def admit(job_id, count):
    with LOCK:
        path = data_root() / 'generation-limits.json'
        value = json.loads(path.read_text()) if path.exists() else {}
        today = datetime.now(timezone.utc).date().isoformat()
        if value.get('date') != today:
            value.update(date=today, submittedPages=0)
        pending = value.setdefault('pending', [])
        if len(pending) >= integer('PANELPLAY_MAX_PENDING_JOBS', 8, 1, 100):
            raise ValueError('The drawing queue is full. Please try again later.')
        if value['submittedPages'] + count > integer('PANELPLAY_DAILY_PAGE_LIMIT', 30, 1, 10000):
            raise ValueError('Today’s drawing allowance has been used. Please come back tomorrow.')
        value['submittedPages'] += count
        pending.append(job_id)
        atomic_json(path, value)


def finish(job_id):
    with LOCK:
        path = data_root() / 'generation-limits.json'
        if path.exists():
            value = json.loads(path.read_text())
            value['pending'] = [key for key in value.get('pending', []) if key != job_id]
            atomic_json(path, value)


def recover():
    with LOCK:
        path = data_root() / 'generation-limits.json'
        if path.exists():
            value = json.loads(path.read_text()); value['pending'] = []
            atomic_json(path, value)
