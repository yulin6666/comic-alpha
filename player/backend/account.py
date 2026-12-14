"""Private profile and atomic credits: generation, grants and verified purchases."""
import json
import uuid
import os
from tenancy import private_root, hosted, OWNER
from hosted_settings import welcome_credits as hosted_welcome_credits
import presentation
from storage import LOCK, atomic_json, now

PRICE=300
PACKS={'starter':3000,'popular':7500,'premium':15000}


def path(): return private_root()/'player-account.json'


def welcome_credits():
    return hosted_welcome_credits() if hosted() else 1500


def get():
    with LOCK:
        if not path().exists():
            initial=welcome_credits()
            atomic_json(path(),{'name':'You','balance':initial,'history':[{'id':'welcome','amount':initial,'label':'Welcome to your story','createdAt':now()}],'reservations':{},'claims':[]})
        return json.loads(path().read_text(encoding='utf-8'))


def public():
    value=get()
    value['name']=presentation.label(value['name'])
    for row in value['history']:row['label']=presentation.ledger_label(row['label'])
    return {key:value[key] for key in ('name','balance','history')} | {'mode':'hosted-beta' if hosted() else 'local-demo','pagePrice':PRICE,'hasRecoveryKey':bool(value.get('recoveryHash')),'spaceId':OWNER.get()}


def entry(value, amount, label):
    value['balance']+=amount
    value['history'].insert(0,{'id':uuid.uuid4().hex,'amount':amount,'label':label,'createdAt':now()})


def profile(body):
    name=body.get('name')
    if not isinstance(name,str) or not 1<=len(name.strip())<=30:raise ValueError('Display name must contain 1–30 characters.')
    with LOCK:
        value=get();value['name']=name.strip();atomic_json(path(),value)
    return public()


def preferences(body):
    raise ValueError('Generation settings are managed by the site owner.')


def claim(body):
    if os.getenv('PANELPLAY_STRIPE_MODE','disabled')!='disabled':raise ValueError('Free demo claims are disabled while Stripe checkout is enabled.')
    if hosted():raise ValueError('Beta credits are provided by the site owner. Top-ups are not available yet.')
    pack=body.get('pack');key=body.get('requestId')
    if pack not in PACKS or not isinstance(key,str) or not 1<=len(key)<=80:raise ValueError('Choose a valid demo credit pack.')
    with LOCK:
        value=get()
        if key not in value['claims']:
            value['claims'].append(key)
            entry(value,PACKS[pack],'Local demo credits claimed')
            atomic_json(path(),value)
    return public()


def purchased_available(value):
    if 'paidBalance' in value:
        return min(max(0,value['balance']),max(0,value['paidBalance']))
    # Conservative legacy migration: assume prior generation debits, net of
    # generation refunds, could have drawn from purchases first.
    invested=sum(value.get('stripePurchases',{}).values())
    spend=sum(-row['amount'] for row in value['history']
              if row['amount']<0 and row['label'].startswith('Illustrate “'))
    returned=sum(row['amount'] for row in value['history']
                 if row['label']=='Unfinished pages · Credits refunded')
    return min(max(0,value['balance']),max(0,invested-max(0,spend-returned)))


def reserve(job_id, identity, count, title, paid_credits=None):
    with LOCK:
        value=get();cost=count*PRICE
        if value['balance']<cost:raise ValueError(f'This task needs {cost} credits. Visit the Credits page to top up.')
        available=purchased_available(value)
        paid_used=(max(0,cost-(value['balance']-available)) if paid_credits is None else paid_credits)
        if not 0<=paid_used<=min(cost,available) or cost-paid_used>value['balance']-available:
            raise ValueError('There are not enough credits for this task.')
        value['paidBalance']=available-paid_used
        value['reservations'][job_id]={'productionId':identity,'count':count,'paidUsed':paid_used}
        entry(value,-cost,f'Illustrate “{presentation.title(title)}” · {count} '+('page' if count==1 else 'pages'))
        atomic_json(path(),value)


def settle(job_id, completed):
    with LOCK:
        value=get();reservation=value['reservations'].pop(job_id,None)
        if not reservation:return
        refund=max(0,reservation['count']-completed)*PRICE
        if refund:
            value['paidBalance']=purchased_available(value)+min(refund,reservation.get('paidUsed',0))
            entry(value,refund,'Unfinished pages · Credits refunded')
        atomic_json(path(),value)


def recover():
    from storage import load
    for job_id,reservation in get()['reservations'].items():
        try:
            work=load('productions',reservation['productionId'])
            completed=sum(any(v.get('jobId')==job_id for v in p['versions']) for p in work['pages'].values())
        except FileNotFoundError:completed=0
        settle(job_id,completed)


def grant(amount, request_id):
    if type(amount) is not int or not 1<=amount<=100000 or not isinstance(request_id,str) or not 1<=len(request_id)<=80:
        raise ValueError('Enter 1–100000 whole credits and a valid request ID.')
    with LOCK:
        value=get()
        key='admin:'+request_id
        if key not in value['claims']:
            value['claims'].append(key)
            entry(value,amount,'Beta credits from the site owner')
            atomic_json(path(),value)
    return public()


def apply_purchase(order_id,target,label):
    """Balance delta and purchase checkpoint share one atomic ledger write."""
    if type(target) is not int or not 0<=target<=15000:raise ValueError('Invalid purchased credit amount.')
    with LOCK:
        value=get();purchases=value.setdefault('stripePurchases',{})
        seen=order_id in purchases;previous=purchases.get(order_id,0)
        if previous==target:return
        delta=target-previous
        value['paidBalance']=max(0,purchased_available(value)+delta)
        entry(value,delta,label+(' · Refund / dispute adjustment' if delta<0 else ' · Credits restored' if seen else ''))
        purchases[order_id]=target
        atomic_json(path(),value)
