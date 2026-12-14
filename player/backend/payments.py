"""Server-priced Stripe Checkout and replay-safe credit reconciliation."""
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import time
from urllib.parse import urlsplit
import stripe
from dotenv import load_dotenv
from flask import abort
import account
import storage
from paths import data_root
from tenancy import hosted, OWNER, visitor, private_root
from hosted_settings import public_url, request_public_url, allowed_origins

load_dotenv(Path(__file__).resolve().parents[1]/'.env.stripe',override=False)

LOCK=threading.RLock()
ORDER_ID=re.compile(r'[a-f0-9]{32}')
# Fully automated cloud image-generation access for personal use (Stripe Tax).
MANAGED_TAX_CODE='txcd_10105001'
PACKS={
    'starter':{'title':'First Move','credits':3000,'amount':499},
    'popular':{'title':'Plot Twist','credits':7500,'amount':999},
    'premium':{'title':'Main Character','credits':15000,'amount':1999},
}
EVENTS={'checkout.session.completed','checkout.session.async_payment_succeeded',
        'checkout.session.async_payment_failed','checkout.session.expired',
        'charge.refunded','charge.dispute.created','charge.dispute.updated','charge.dispute.closed'}


def mode():return os.getenv('PANELPLAY_STRIPE_MODE','disabled')


def settings():
    selected=mode();key=os.getenv('STRIPE_SECRET_KEY','');secret=os.getenv('STRIPE_WEBHOOK_SECRET','')
    origin=public_url() or ('http://localhost:8101' if not hosted() else '')
    parsed=urlsplit(origin)
    valid_origin=(parsed.scheme=='https' or (parsed.scheme=='http' and parsed.hostname in {'localhost','127.0.0.1','::1'}))
    valid_origin=valid_origin and bool(parsed.netloc) and not (parsed.path or parsed.query or parsed.fragment or parsed.username)
    prefix=('sk_live_','rk_live_') if selected=='live' else ('sk_test_','rk_test_')
    ready=(selected in {'test','live'} and key.startswith(prefix) and len(key)>12
           and secret.startswith('whsec_') and len(secret)>10 and valid_origin)
    if selected=='live' and (not hosted() or parsed.scheme!='https'):ready=False
    return {'mode':selected,'ready':bool(ready),'key':key,'secret':secret,'origin':origin.rstrip('/')}


def catalog():
    config=settings()
    return {'enabled':config['ready'],'mode':config['mode'],'requiresRecovery':False,
            'pagePrice':account.PRICE,'welcomeCredits':account.welcome_credits(),
            'message':('Secure checkout is ready.' if config['ready'] else 'Checkout is being configured. Please check back soon.'),
            'packs':[{'id':key,**value,'currency':'usd'} for key,value in PACKS.items()]}


def client():
    config=settings()
    if not config['ready']:raise ValueError('Stripe checkout is not configured yet.')
    return stripe.StripeClient(config['key'],max_network_retries=0,http_client=stripe.RequestsClient(timeout=8))


def owner():return OWNER.get() or 'local'


def _dict(value):return value if isinstance(value,dict) else value.to_dict()


def _path(identity):
    if not isinstance(identity,str) or not ORDER_ID.fullmatch(identity):raise FileNotFoundError('Purchase not found.')
    return data_root()/'payment-orders'/f'{identity}.json'


def _load(identity,owned=False):
    path=_path(identity)
    if not path.is_file():raise FileNotFoundError('Purchase not found.')
    order=json.loads(path.read_text())
    if owned and (order['owner']!=owner() or order['hosted']!=hosted()):raise FileNotFoundError('Purchase not found.')
    return order


def _save(order):storage.atomic_json(_path(order['id']),order)


def public(order):
    return {key:order.get(key) for key in ('id','pack','credits','amount','currency','status','credited','mode','createdAt')}


def get_order(identity):
    with LOCK:return public(_load(identity,owned=True))


def checkout(body):
    if not isinstance(body,dict) or set(body)!={'pack','requestId'}:raise ValueError('Choose a credit pack and a valid request ID.')
    pack=body['pack'];request_id=body['requestId']
    if pack not in PACKS or not isinstance(request_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{16,80}',request_id):
        raise ValueError('Choose a credit pack and a valid request ID.')
    config=settings();api=client()
    identity=hashlib.sha256(f'{hosted()}:{owner()}:{config["mode"]}:{request_id}'.encode()).hexdigest()[:32]
    with LOCK:
        try:
            order=_load(identity,owned=True)
            if order['pack']!=pack:raise ValueError('This purchase request belongs to another pack. Start a new checkout.')
        except FileNotFoundError:
            recent=[json.loads(p.read_text()) for p in (data_root()/'payment-orders').glob('*.json')]
            if sum(o['owner']==owner() and o['hosted']==hosted() and o['created']>time.time()-3600 for o in recent)>=8:
                abort(429,description='Too many checkout attempts. Try again later.')
            schema=3 if config['mode']=='live' else 2
            order={'id':identity,'owner':owner(),'hosted':hosted(),'pack':pack,**PACKS[pack],
                   'currency':'usd','mode':config['mode'],'created':int(time.time()),'createdAt':storage.now(),
                   'status':'creating','credited':0,'sessionId':None,
                   'returnOrigin':request_public_url() if hosted() else config['origin'],
                   'checkoutSchema':schema,'stripeIdempotencyKey':f'panelplay-v{schema}-'+identity}
            _save(order)
        origin=order.get('returnOrigin',config['origin'])
        if hosted() and origin not in allowed_origins():raise ValueError('This checkout address is no longer enabled.')
        if order.get('sessionId'):
            if order['status'] in {'creating','open'}:return {'url':order['checkoutUrl'],'orderId':identity}
            return {'url':origin+'/?checkout=success&order='+identity+'#coins','orderId':identity}
        # Stripe retains idempotency keys for at least 24 h. Never recreate an
        # ambiguous old checkout after that window with the same purchase intent.
        if time.time()-order['created']>23*3600:raise ValueError('This checkout attempt expired. Start a new purchase.')
        product={'name':f'{order["credits"]:,} PanelPlay credits'}
        price={'currency':'usd','unit_amount':order['amount'],'product_data':product}
        params={'mode':'payment','line_items':[{'quantity':1,'price_data':price}],
            'client_reference_id':identity,'metadata':{'panelplay_order':identity},
            'payment_intent_data':{'metadata':{'panelplay_order':identity}},
            'success_url':origin+'/?checkout=success&order='+identity+'#coins',
            'cancel_url':origin+'/?checkout=canceled&order='+identity+'#coins'}
        if order.get('checkoutSchema')==3:
            product.update(tax_code=MANAGED_TAX_CODE,description=(
                f"Prepaid access to generate {order['credits']//300} comic pages with PanelPlay's "
                "automated cloud service. Usable only in PanelPlay; no cash value or transfers."))
            price['tax_behavior']='inclusive'
            params['managed_payments']={'enabled':True}
        else:
            params['allowed_payment_method_types']=['card']
        session=_dict(api.v1.checkout.sessions.create(params,
            options={'idempotency_key':order.get('stripeIdempotencyKey','panelplay-'+identity)}))
        if order.get('checkoutSchema')==3:
            _check(session.get('livemode') is True and (session.get('managed_payments') or {}).get('enabled') is True)
        url=session.get('url','');parsed=urlsplit(url)
        if parsed.scheme!='https' or parsed.hostname!='checkout.stripe.com':
            raise ValueError('Stripe returned an unsupported checkout address.')
        order.update(sessionId=session['id'],checkoutUrl=url,status='open');_save(order)
        return {'url':url,'orderId':identity}


def _check(condition):
    if not condition:raise ValueError('The Stripe payment does not match this purchase.')


def _sync(order,api):
    _check(order['mode']==mode() and order['hosted']==hosted())
    session=_dict(api.v1.checkout.sessions.retrieve(order['sessionId'],{'expand':['payment_intent.latest_charge']}))
    _check(session['id']==order['sessionId'] and session.get('client_reference_id')==order['id'])
    _check(session.get('metadata',{}).get('panelplay_order')==order['id'])
    _check(session.get('livemode')==(order['mode']=='live') and session.get('mode')=='payment')
    _check(session.get('currency')=='usd' and session.get('amount_total')==order['amount'])
    managed=order.get('checkoutSchema')==3
    if managed:
        _check((session.get('managed_payments') or {}).get('enabled') is True)
    if session.get('payment_status')!='paid' or session.get('status')!='complete':
        order['status']='expired' if session.get('status')=='expired' else 'pending'
        _save(order);return public(order)
    intent=session.get('payment_intent')
    _check(isinstance(intent,dict) and intent.get('status')=='succeeded')
    _check(intent.get('amount_received')==order['amount'] and intent.get('currency')=='usd')
    _check(intent.get('metadata',{}).get('panelplay_order')==order['id'])
    charge=intent.get('latest_charge')
    _check(isinstance(charge,dict) and charge.get('paid') is True and charge.get('captured') is True)
    _check(charge.get('payment_intent')==intent['id'])
    charge_amount,charge_currency=charge.get('amount'),charge.get('currency')
    _check(type(charge_amount) is int and charge_amount>0)
    if managed and charge_currency!='usd':
        # Stripe keeps Checkout and PaymentIntent in integration currency. If
        # the charge reports the buyer's currency, verify Stripe's presentation.
        shown=session.get('presentment_details') or intent.get('presentment_details') or {}
        _check(charge_currency==shown.get('presentment_currency') and
               charge_amount==shown.get('presentment_amount'))
    else:
        _check(charge_amount==order['amount'] and charge_currency=='usd')
    refunded=charge.get('amount_refunded',0);_check(type(refunded) is int and 0<=refunded<=charge_amount)
    blocked=False
    if charge.get('disputed'):
        disputes=_dict(api.v1.disputes.list({'payment_intent':intent['id'],'limit':100}))
        blocked=bool(disputes.get('has_more')) or not disputes.get('data') or any(d.get('status') not in {'won','warning_closed'} for d in disputes['data'])
    target=0 if blocked else order['credits']*(charge_amount-refunded)//charge_amount
    state='disputed' if blocked else 'refunded' if refunded==charge_amount else 'partially_refunded' if refunded else 'paid'
    order.update(status=state,refunded=refunded,paymentIntent=intent['id'],credited=target)
    # Save desired state first. The account ledger is the atomic source of truth
    # for how many credits were applied; a replay repairs either crash boundary.
    _save(order)
    context=visitor(order['owner'])
    with context:
        account.apply_purchase(order['id'],target,f'Stripe · {order["credits"]:,} credits · ${order["amount"]/100:.2f}')
    return public(order)


def sync(identity):
    with LOCK:
        order=_load(identity,owned=True)
        if not order.get('sessionId'):return public(order)
        return _sync(order,client())


def webhook(raw,signature):
    config=settings()
    if not config['ready']:abort(503,description='Stripe checkout is not configured yet.')
    if len(raw)>256*1024:abort(413)
    try:event=_dict(stripe.Webhook.construct_event(raw,signature,config['secret'],tolerance=300))
    except (ValueError,stripe.SignatureVerificationError):abort(400,description='Invalid Stripe webhook signature.')
    _check(event.get('livemode')==(config['mode']=='live'))
    if event['type'] not in EVENTS:return {'received':True,'ignored':True}
    obj=event['data']['object'];api=client()
    if event['type'].startswith('checkout.session.'):
        identity=obj.get('client_reference_id')
        if not isinstance(identity,str) or not ORDER_ID.fullmatch(identity):return {'received':True,'ignored':True}
    else:
        intent=obj.get('payment_intent')
        if not isinstance(intent,str):return {'received':True,'ignored':True}
        payment=_dict(api.v1.payment_intents.retrieve(intent))
        identity=payment.get('metadata',{}).get('panelplay_order')
        if not isinstance(identity,str) or not ORDER_ID.fullmatch(identity):return {'received':True,'ignored':True}
    with LOCK:
        try:order=_load(identity)
        except FileNotFoundError:return {'received':True,'ignored':True}
        if event['type'].startswith('checkout.session.'):
            # A webhook can arrive before the create response is saved.
            if order.get('sessionId') is None:
                _check(obj.get('metadata',{}).get('panelplay_order')==identity)
                order['sessionId']=obj['id'];_save(order)
            _check(order['sessionId']==obj['id'])
        if order.get('sessionId'):_sync(order,api)
    return {'received':True}
