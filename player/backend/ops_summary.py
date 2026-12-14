"""Aggregate-only status for a separately hosted monitor."""
import hmac
import json
import os
from datetime import datetime, timedelta, timezone
from itertools import islice
import sqlite3
import time
from flask import abort, request
import limits
import ops_incidents
from paths import data_root
from tenancy import hosted, VISITOR_ID


def summary():
    token=os.getenv('PANELPLAY_OPS_TOKEN','').encode()
    header=request.headers.get('Authorization','').encode()
    if not hosted() or len(token)<32 or not hmac.compare_digest(header,b'Bearer '+token):
        abort(404)
    report=limits.snapshot()
    report['volumeUsedPercent']=_volume()
    report['incidentCounters']=ops_incidents.snapshot()
    report['uncreditedPaidOver5m']=_locally_known_uncredited()
    report['newAccounts']=_accounts(report['utcDate'])
    if report['yesterday'] is not None:
        report['yesterday']['newAccounts']=_accounts(report['yesterday']['utcDate'])
    return report


def _accounts(day):
    path=data_root()/'auth.sqlite'
    if not path.is_file():return 0
    start=datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2) as db:
        return db.execute('SELECT count(*) FROM users WHERE created>=? AND created<?',
                          (start.timestamp(),(start+timedelta(days=1)).timestamp())).fetchone()[0]


def _volume():
    try:info=os.statvfs(data_root())
    except OSError:return None
    return round(100*(info.f_blocks-info.f_bavail)/info.f_blocks,1) if info.f_blocks else None


def _locally_known_uncredited():
    """Compare Stripe-confirmed orders seen by this app with actual credits.
    Cannot detect a checkout that never reached the application via webhook/sync.
    A complete cross-check would query Stripe independently.
    """
    files=list(islice((data_root()/'payment-orders').glob('*.json'),2001))
    if len(files)>2000:return None
    total=0
    cutoff=time.time()-300
    for path in files:
        try:
            if path.stat().st_mtime>cutoff:continue
            order=json.loads(path.read_text())
            if order.get('status') not in {'paid','partially_refunded'} or not order.get('credited'):continue
            owner=order.get('owner','')
            if not isinstance(owner,str) or not VISITOR_ID.fullmatch(owner):return None
            ledger=data_root()/'visitors'/owner/'player-account.json'
            actual=json.loads(ledger.read_text()).get('stripePurchases',{}) if ledger.is_file() else {}
            total+=actual.get(order['id'],0)<order['credited']
        except (OSError,ValueError,KeyError,AttributeError,TypeError):
            return None
    return total
