"""Persistent capacity reservation and aggregate stats for one hosted worker."""
import json
import time
from datetime import datetime, timedelta, timezone
from paths import data_root
from storage import LOCK, atomic_json
from hosted_settings import integer

_FIELDS=('submittedPages','freeSubmittedPages','completedPages','failedPages')


def _load():
    path=data_root()/'generation-limits.json'
    value=json.loads(path.read_text()) if path.exists() else {}
    date=datetime.now(timezone.utc).date()
    today=date.isoformat()
    days=value.setdefault('days',{})
    if value.get('date') and value['date'] not in days:
        # Legacy work is not classified. Treat it as trial use today so a
        # midday rollout cannot reopen the free budget or total capacity.
        historical=value.get('submittedPages',0)
        days[value['date']]={'submittedPages':historical,'freeSubmittedPages':historical}
    day=days.setdefault(today,{})
    for key in _FIELDS:day.setdefault(key,0)
    value.update(date=today,pending=value.get('pending',[]),jobs=value.get('jobs',{}))
    cutoff=(date-timedelta(days=7)).isoformat()
    value['days']={k:v for k,v in days.items() if k>=cutoff}
    return path,value,day


def admit(job_id, count, *, owner, cost, balance, purchased):
    with LOCK:
        path,value,day=_load()
        total=integer('PANELPLAY_DAILY_PAGE_LIMIT',30,1,10000)
        queue=integer('PANELPLAY_MAX_PENDING_JOBS',8,1,100)
        if day['submittedPages']+count>total:
            raise ValueError('Today’s drawing allowance has been used. Please come back after 00:00 UTC. No credits were deducted.')
        if len(value['pending'])>=queue:
            raise ValueError('The drawing queue is full. Please try again later. No credits were deducted.')
        if any(j.get('owner')==owner for j in value['jobs'].values()):
            raise ValueError('You already have a drawing task in progress. Please wait for it to finish.')
        if balance<cost:
            raise ValueError(f'This task needs {cost} credits. Visit the Credits page to top up.')
        # Only a fully funded purchased page uses the paid capacity. Prefer
        # bonus credits while available, then allow paid capacity if trial is full.
        from account import PRICE
        free_daily=max(0,min(total,integer('PANELPLAY_FREE_DAILY_PAGE_LIMIT',6,0,10000))-day['freeSubmittedPages'])
        trial_queue_full=sum(j['free']>0 for j in value['jobs'].values())>=min(2,max(1,queue-1))
        if trial_queue_full:
            free_daily=0
        paid=max(0,cost-(balance-purchased),(count-free_daily)*PRICE)
        if paid>purchased:
            if trial_queue_full:
                raise ValueError('Free drawing is paused while the trial queue is full. Please try again later. No credits were deducted.')
            raise ValueError('Free drawing is paused for now. Try again after 00:00 UTC, or use purchased credits. No credits were deducted.')
        free=count-paid//PRICE
        if free>free_daily:
            raise ValueError('Free drawing is paused for now. Please try again later. No credits were deducted.')
        day['submittedPages']+=count
        day['freeSubmittedPages']+=free
        value['pending'].append(job_id)
        value['jobs'][job_id]={'owner':owner,'count':count,'free':free,'date':value['date'],'queuedAt':time.time(),'status':'queued'}
        atomic_json(path,value)
        return paid


def mark_running(job_id):
    with LOCK:
        path,value,_=_load()
        job=value['jobs'].get(job_id)
        if job:
            job['status']='running'
            atomic_json(path,value)


def finish(job_id, completed=0, *, undo=False):
    with LOCK:
        path,value,_=_load()
        if job_id not in value['pending']:return
        value['pending'].remove(job_id)
        job=value['jobs'].pop(job_id,None)
        if job:
            day=value['days'].get(job['date'])
            if day is not None:
                if undo:
                    day['submittedPages']-=job['count']
                    day['freeSubmittedPages']-=job['free']
                else:
                    done=min(job['count'],max(0,completed))
                    day['completedPages']=day.get('completedPages',0)+done
                    day['failedPages']=day.get('failedPages',0)+job['count']-done
        atomic_json(path,value)


def recover():
    with LOCK:
        path,value,_=_load()
        if path.exists():
            # No attempt slots are restored on restart: calls may already
            # have reached the provider. Credit recovery is handled separately.
            value.update(pending=[],jobs={})
            atomic_json(path,value)


def snapshot():
    with LOCK:
        _,value,day=_load()
        today=value['date']
        yesterday=(datetime.fromisoformat(today).date()-timedelta(days=1)).isoformat()
        previous=value['days'].get(yesterday)
        ages=[time.time()-job['queuedAt'] for job in value['jobs'].values() if job['status']=='queued']
        return {'utcDate':today,**day,'pendingJobs':len(value['pending']),
                'oldestQueuedSeconds':max(0,int(max(ages,default=0))),
                'yesterday':({'utcDate':yesterday,**previous} if previous is not None else None)}
