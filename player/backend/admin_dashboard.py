"""Read-only local overview, rendered only by the authenticated hosted admin."""
from datetime import datetime, timedelta, timezone
from itertools import islice
import json

import auth
from hosted_settings import integer
import limits
from paths import data_root
from payments import ORDER_ID
from storage import ID_PATTERN
from tenancy import VISITOR_ID, visitors

PAID = {'paid', 'partially_refunded', 'refunded', 'disputed'}
STATES = PAID | {'creating', 'open', 'pending', 'expired'}
ORDER_LIMIT = 5000


def _stamp(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime('%Y-%m-%d %H:%M') if ts else '未知'


def _accounts(start, week):
    with auth.database() as db:
        counts = db.execute("""
            SELECT count(*) AS total, count(*) FILTER (WHERE created>=?) AS today,
                   count(*) FILTER (WHERE created>=?) AS week,
                   count(*) FILTER (WHERE v.user_id IS NOT NULL OR g.user_id IS NOT NULL) AS verified
              FROM users u
              LEFT JOIN verified_emails v ON v.user_id=u.id AND v.email=u.email
              LEFT JOIN oauth_identities g ON g.user_id=u.id AND g.provider='google' AND g.email=u.email
        """, (start, week)).fetchone()
        recent = db.execute("""
            SELECT u.workspace, u.created,
                   CASE WHEN g.user_id IS NOT NULL THEN 'Google'
                        WHEN v.user_id IS NOT NULL THEN '邮箱' ELSE '未验证' END AS channel
              FROM users u
              LEFT JOIN verified_emails v ON v.user_id=u.id AND v.email=u.email
              LEFT JOIN oauth_identities g ON g.user_id=u.id AND g.provider='google' AND g.email=u.email
             ORDER BY created DESC, u.id LIMIT 8
        """).fetchall()
    return dict(counts), recent


def _read_order(path, now):
    if path.is_symlink() or path.stat().st_size > 65536:
        raise ValueError
    item = json.loads(path.read_text(encoding='utf8'))
    if not isinstance(item, dict):
        raise ValueError
    if item.get('mode') == 'test' or item.get('hosted') is False:
        return None
    if (item.get('hosted') is not True or item.get('mode') != 'live'
            or not ORDER_ID.fullmatch(path.stem) or item['id'] != path.stem
            or not VISITOR_ID.fullmatch(item['owner']) or item['status'] not in STATES
            or item['currency'] != 'usd'
            or any(type(item[k]) is not int or item[k] < 0 for k in ('amount', 'credited'))):
        raise ValueError
    ts = item.get('created')
    ts = ts if type(ts) is int and 0 < ts <= now else 0
    return dict(ts=ts, created=_stamp(ts), identity=path.stem[:10], workspace=item['owner'][:10],
                state=item['status'], cents=item['amount'], credits=item['credited'])


def _orders(now, start, week):
    records = []
    skipped = 0
    for index, path in enumerate(islice((data_root() / 'payment-orders').glob('*.json'), ORDER_LIMIT + 1)):
        if index == ORDER_LIMIT:
            return None  # Do not show a biased total or "latest" subset.
        try:
            order = _read_order(path, now)
        except (OSError, ValueError, KeyError, TypeError):
            skipped += 1
            continue
        if order:
            records.append(order)
    records.sort(key=lambda r: r['ts'], reverse=True)
    periods = []
    for title, cutoff in [('今日', start), ('近 7 天', week), ('累计', 0)]:
        cohort = [r for r in records if r['ts'] >= cutoff]
        paid = [r for r in cohort if r['state'] in PAID]
        periods.append(dict(title=title, orders=len(cohort), purchases=len(paid),
                            gross=sum(r['cents'] for r in paid),
                            refunds=sum(r['state'] in {'refunded', 'partially_refunded'} for r in paid),
                            disputes=sum(r['state'] == 'disputed' for r in paid),
                            credits=sum(r['credits'] for r in paid)))
    return dict(periods=periods, recent=records[:8], skipped=skipped,
                undated=sum(not r['ts'] for r in records))


def _usage(day):
    # Same legacy normalization as admission; _load does not persist anything.
    with limits.LOCK:
        _, value, _ = limits._load()
    days = []
    for offset in range(7):
        date = (day - timedelta(days=offset)).isoformat()
        counts = value['days'].get(date, {})
        days.append(dict(date=date, **{k: counts.get(k) for k in limits._FIELDS}))
    total = integer('PANELPLAY_DAILY_PAGE_LIMIT', 30, 1, 10000)
    return dict(days=days, pending=len(value['pending']), total=total,
                trial=min(total, integer('PANELPLAY_FREE_DAILY_PAGE_LIMIT', 6, 0, 10000)))


def work_count(identity):
    # Count saved records without loading comic content, templates or images.
    base = data_root() / 'visitors' / identity / 'productions'
    return sum(1 for folder in base.glob('pc_*')
               if ID_PATTERN.fullmatch(folder.name) and not folder.is_symlink()
               and (folder / 'manifest.json').is_file())


def _live_rows(recent):
    # Polling needs balances for at most eight users. Do not materialize
    # workspace histories, moderation queues or admin forms on each tick.
    ids = {row['workspace'] for row in recent}
    rows = []
    for identity in visitors():
        balance = '—'
        if identity in ids:
            ledger = data_root() / 'visitors' / identity / 'player-account.json'
            try:
                value = json.loads(ledger.read_text())['balance']
                if type(value) is int:
                    balance = value
            except (OSError, ValueError, KeyError, TypeError):
                pass
        rows.append(dict(id=identity, works=work_count(identity), balance=balance))
    return rows


def overview(rows=None):
    now = datetime.now(timezone.utc)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    bounds = (int(start.timestamp()), int((start - timedelta(days=6)).timestamp()))
    counts, recent = _accounts(*bounds)
    if rows is None:
        rows = _live_rows(recent)
    spaces = {r['id']: r for r in rows}
    users = [dict(workspace=r['workspace'][:10], created=_stamp(r['created']), channel=r['channel'],
                  works=spaces.get(r['workspace'], {}).get('works', '—'),
                  balance=spaces.get(r['workspace'], {}).get('balance', '—')) for r in recent]
    try:
        usage = _usage(now.date())
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        usage = None
    return dict(at=now.strftime('%Y-%m-%d %H:%M:%S'), counts=counts, users=users, workspaces=len(rows),
                works=sum(row['works'] for row in rows), usage=usage,
                sales=_orders(now.timestamp(), *bounds))
