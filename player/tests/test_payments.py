import copy
import hashlib
import hmac
import json
import os
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import time
import unittest
from unittest.mock import MagicMock,patch
import stripe
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from auth_helpers import signed_client
import app,account,payments


class PaymentTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.env=patch.dict(os.environ,{'PANELPLAY_DATA_DIR':self.temp.name,'PANELPLAY_STRIPE_MODE':'test',
            'STRIPE_SECRET_KEY':'sk_test_fixture_not_real','STRIPE_WEBHOOK_SECRET':'whsec_fixture_not_real',
            'PANELPLAY_PUBLIC_URL':'http://localhost:8101'},clear=True);self.env.start()
        self.api=MagicMock();self.patch=patch.object(payments,'client',return_value=self.api);self.patch.start()
        self.client=signed_client(app.create_app());self.sessions={}
        self.api.v1.checkout.sessions.create.side_effect=self.create_session
        self.api.v1.checkout.sessions.retrieve.side_effect=lambda identity,*args:stripe.StripeObject.construct_from(copy.deepcopy(self.sessions[identity]),'fixture')
        self.api.v1.payment_intents.retrieve.side_effect=lambda identity:next(s['payment_intent'] for s in self.sessions.values() if s['payment_intent']['id']==identity)
        self.api.v1.disputes.list.return_value={'data':[],'has_more':False}
    def tearDown(self):self.patch.stop();self.env.stop();self.temp.cleanup()
    def create_session(self,params,options):
        live=payments.mode()=='live';identity=params['client_reference_id'];sid=('cs_live_' if live else 'cs_test_')+identity;amount=params['line_items'][0]['price_data']['unit_amount']
        value={'id':sid,'object':'checkout.session','livemode':live,'mode':'payment','currency':'usd','managed_payments':params.get('managed_payments'),
            'amount_total':amount,'status':'open','payment_status':'unpaid','client_reference_id':identity,
            'metadata':params['metadata'],'url':'https://checkout.stripe.com/c/pay/'+sid,
            'payment_intent':{'object':'payment_intent','id':'pi_'+identity,'currency':'usd','status':'succeeded',
                'amount_received':amount,'metadata':params['payment_intent_data']['metadata'],
                'latest_charge':{'object':'charge','id':'ch_'+identity,'amount':amount,'currency':'usd',
                    'payment_intent':'pi_'+identity,'paid':True,'captured':True,'amount_refunded':0,'disputed':False}}}
        self.sessions[sid]=value
        return stripe.StripeObject.construct_from(value,'fixture')
    def checkout(self,pack='starter',request_id='checkout-fixture-0001'):
        result=self.client.post('/api/payments/checkout',json={'pack':pack,'requestId':request_id})
        self.assertEqual(result.status_code,200,result.get_json());identity=result.get_json()['orderId']
        return identity,self.sessions[('cs_live_' if payments.mode()=='live' else 'cs_test_')+identity]
    def paid(self,session):session.update(payment_status='paid',status='complete')
    def event(self,session,event_type='checkout.session.completed',signature=True,event_id='evt_fixture'):
        obj=session if event_type.startswith('checkout.session.') else {'object':'charge','payment_intent':session['payment_intent']['id']}
        raw=json.dumps({'id':event_id,'object':'event','livemode':False,'type':event_type,'data':{'object':obj}}).encode()
        timestamp=str(int(time.time()))
        digest=hmac.new(os.environ['STRIPE_WEBHOOK_SECRET'].encode(),timestamp.encode()+b'.'+raw,hashlib.sha256).hexdigest()
        return self.client.post('/api/payments/webhook',data=raw,content_type='application/json',
            headers={'Stripe-Signature':f't={timestamp},v1={digest}' if signature else 'bad'})

    def test_catalog_exact_prices_and_private_keys_never_reach_the_browser(self):
        value=self.client.get('/api/payments/config').get_json()
        self.assertEqual([(p['credits'],p['amount']) for p in value['packs']],[(3000,499),(7500,999),(15000,1999)])
        self.assertTrue(value['enabled']);self.assertEqual(value['welcomeCredits'],1500);self.assertEqual(value['pagePrice'],300)
        self.assertNotIn('sk_test_fixture',json.dumps(value));self.assertNotIn('whsec_',json.dumps(value))
        with patch.dict(os.environ,{'STRIPE_SECRET_KEY':''}):self.assertFalse(payments.catalog()['enabled'])
        with patch.dict(os.environ,{'PANELPLAY_STRIPE_MODE':'live','STRIPE_SECRET_KEY':'sk_live_fixture_not_real'}):self.assertFalse(payments.catalog()['enabled'])

    def test_checkout_is_server_priced_and_repeated_requests_reuse_the_same_session(self):
        identity,session=self.checkout();again=self.client.post('/api/payments/checkout',json={'pack':'starter','requestId':'checkout-fixture-0001'})
        self.assertEqual(again.get_json()['orderId'],identity);self.assertEqual(self.api.v1.checkout.sessions.create.call_count,1)
        params=self.api.v1.checkout.sessions.create.call_args.args[0]
        from stripe.params.checkout._session_create_params import SessionCreateParams
        self.assertFalse(set(params)-set(SessionCreateParams.__annotations__))
        self.assertEqual(params['allowed_payment_method_types'],['card'])
        self.assertNotIn('payment_method_types',params)
        self.assertEqual(params['line_items'][0]['price_data']['unit_amount'],499)
        self.assertEqual(params['line_items'][0]['quantity'],1);self.assertEqual(params['mode'],'payment')
        self.assertEqual(self.api.v1.checkout.sessions.create.call_args.kwargs['options']['idempotency_key'],'panelplay-v2-'+identity)
        self.assertEqual(account.get()['balance'],1500)
        for body in [{'pack':'starter','requestId':'checkout-fixture-0001','credits':90000},
                     {'pack':'bad','requestId':'checkout-fixture-0001'},
                     {'pack':'premium','requestId':'checkout-fixture-0001'}]:
            self.assertEqual(self.client.post('/api/payments/checkout',json=body).status_code,400)
        self.assertEqual(self.client.post('/api/account/claim',json={'pack':'premium','requestId':'free'}).status_code,400)

    def test_live_checkout_uses_managed_payments_for_prepurchased_service(self):
        with patch.object(payments,'hosted',return_value=True), patch.dict(os.environ,{
            'PANELPLAY_STRIPE_MODE':'live','STRIPE_SECRET_KEY':'rk_live_fixture_not_real',
            'PANELPLAY_PUBLIC_URL':'https://panelplay.example.test'}):
            identity,session=self.checkout()
            params=self.api.v1.checkout.sessions.create.call_args.args[0]
            price=params['line_items'][0]['price_data']
            self.assertEqual(params['managed_payments'],{'enabled':True})
            self.assertNotIn('allowed_payment_method_types',params)
            self.assertNotIn('adaptive_pricing',params)
            self.assertEqual(price['tax_behavior'],'inclusive')
            self.assertEqual(price['product_data']['tax_code'],'txcd_10105001')
            self.assertEqual(payments._load(identity)['checkoutSchema'],3)
            self.assertEqual(self.api.v1.checkout.sessions.create.call_args.kwargs['options']['idempotency_key'],'panelplay-v3-'+identity)
            self.paid(session)
            session['managed_payments']={'enabled':False}
            response=self.client.post(f'/api/payments/orders/{identity}/sync')
            self.assertEqual(response.status_code,400,response.text)
            self.assertEqual(account.get()['balance'],1500)
            session['managed_payments']={'enabled':True}
            self.assertEqual(self.client.post(f'/api/payments/orders/{identity}/sync').status_code,200)
            self.assertEqual(account.get()['balance'],4500)

    def test_live_localized_charge_verifies_stripe_amount_and_refunds_proportionally(self):
        with patch.object(payments,'hosted',return_value=True), patch.dict(os.environ,{
            'PANELPLAY_STRIPE_MODE':'live','STRIPE_SECRET_KEY':'rk_live_fixture_not_real',
            'PANELPLAY_PUBLIC_URL':'https://panelplay.example.test'}):
            identity,session=self.checkout()
            self.paid(session)
            path=f'/api/payments/orders/{identity}/sync'
            charge=session['payment_intent']['latest_charge']
            charge.update(currency='cad',amount=700)
            self.assertEqual(self.client.post(path).status_code,400)
            session['presentment_details']={'presentment_currency':'cad','presentment_amount':700}
            self.assertEqual(self.client.post(path).status_code,200)
            self.assertEqual(account.get()['balance'],4500)
            charge['amount_refunded']=350
            self.assertEqual(self.client.post(path).status_code,200)
            self.assertEqual(account.get()['balance'],3000)
            self.assertEqual(self.client.post(path).status_code,200)
            self.assertEqual(account.get()['balance'],3000)

    def test_connection_failure_retries_the_original_stripe_idempotency_key(self):
        self.api.v1.checkout.sessions.create.side_effect=stripe.APIConnectionError('PRIVATE-UPSTREAM-DETAIL')
        response=self.client.post('/api/payments/checkout',json={'pack':'starter','requestId':'checkout-fixture-0001'})
        self.assertEqual(response.status_code,503);self.assertNotIn('PRIVATE-UPSTREAM-DETAIL',response.text)
        first=self.api.v1.checkout.sessions.create.call_args
        self.api.v1.checkout.sessions.create.side_effect=self.create_session
        self.checkout();self.assertEqual(self.api.v1.checkout.sessions.create.call_args,first)

    def test_unknown_legacy_attempt_does_not_automatically_rotate_its_idempotency_key(self):
        identity=hashlib.sha256(b'False:local:test:checkout-fixture-0001').hexdigest()[:32]
        order={'id':identity,'owner':'local','hosted':False,'pack':'starter',**payments.PACKS['starter'],
            'currency':'usd','mode':'test','created':int(time.time()),'createdAt':'fixture',
            'status':'creating','credited':0,'sessionId':None}
        payments._save(order)
        self.checkout()
        self.assertEqual(self.api.v1.checkout.sessions.create.call_args.kwargs['options']['idempotency_key'],'panelplay-'+identity)

    def test_signed_webhook_and_server_sync_fulfill_once_even_with_different_event_ids(self):
        identity,session=self.checkout();self.paid(session)
        self.assertEqual(self.event(session,signature=False).status_code,400);self.assertEqual(account.get()['balance'],1500)
        for event_id in ['evt_one','evt_one','evt_two']:
            self.assertEqual(self.event(session,event_id=event_id).status_code,200)
        self.assertEqual(self.client.post(f'/api/payments/orders/{identity}/sync').status_code,200)
        self.assertEqual(account.get()['balance'],4500)
        self.assertEqual(len([r for r in account.get()['history'] if r['amount']==3000]),1)
        self.assertEqual(self.client.get('/api/payments/orders/'+'a'*32).status_code,404)

    def test_unpaid_checkout_never_grants_and_async_success_can_complete_it(self):
        identity,session=self.checkout();session['status']='complete'
        self.assertEqual(self.event(session).status_code,200);self.assertEqual(account.get()['balance'],1500)
        self.paid(session);self.assertEqual(self.event(session,'checkout.session.async_payment_succeeded').status_code,200)
        self.assertEqual(account.get()['balance'],4500)
        self.assertEqual(self.client.get(f'/api/payments/orders/{identity}').get_json()['status'],'paid')

    def test_wrong_amount_currency_mode_or_owner_reference_never_grants_credits(self):
        identity,session=self.checkout();self.paid(session);original=copy.deepcopy(session)
        for change in [{'amount_total':1},{'currency':'eur'},{'livemode':True},{'client_reference_id':'f'*32}]:
            session.update(original);session.update(change)
            response=self.client.post(f'/api/payments/orders/{identity}/sync')
            self.assertEqual(response.status_code,400,response.text);self.assertEqual(account.get()['balance'],1500)

    def test_partial_full_refunds_and_out_of_order_success_do_not_mint_credits(self):
        identity,session=self.checkout();self.paid(session);self.event(session)
        charge=session['payment_intent']['latest_charge'];charge['amount_refunded']=250
        self.assertEqual(self.event(session,'charge.refunded').status_code,200)
        self.assertEqual(account.get()['balance'],1500+3000*249//499)
        self.event(session);self.assertEqual(account.get()['balance'],1500+3000*249//499)
        charge['amount_refunded']=499;self.event(session,'charge.refunded');self.assertEqual(account.get()['balance'],1500)
        self.event(session,'charge.refunded');self.assertEqual(account.get()['balance'],1500)

    def test_refunded_spent_credits_can_make_a_debt_and_block_further_drawing(self):
        identity,session=self.checkout();self.paid(session);self.event(session)
        account.reserve('test-reservation','pc_'+'a'*24,15,'Fixture');self.assertEqual(account.get()['balance'],0)
        session['payment_intent']['latest_charge']['amount_refunded']=499;self.event(session,'charge.refunded')
        self.assertEqual(account.get()['balance'],-3000)
        with self.assertRaises(ValueError):account.reserve('new-reservation','pc_'+'a'*24,1,'Fixture')

    def test_disputed_payment_is_held_and_won_dispute_restores_only_once(self):
        identity,session=self.checkout();self.paid(session);self.event(session)
        session['payment_intent']['latest_charge']['disputed']=True
        self.api.v1.disputes.list.return_value={'data':[{'status':'under_review'}],'has_more':False}
        self.event(session,'charge.dispute.created');self.assertEqual(account.get()['balance'],1500)
        self.api.v1.disputes.list.return_value={'data':[{'status':'won'}],'has_more':False}
        self.event(session,'charge.dispute.closed');self.event(session,'charge.dispute.created');self.assertEqual(account.get()['balance'],4500)

    def test_crash_before_or_after_ledger_write_is_repaired_without_double_credit(self):
        identity,session=self.checkout();self.paid(session)
        with patch.object(account,'apply_purchase',side_effect=RuntimeError('before-ledger')):
            self.assertEqual(self.event(session).status_code,500)
        self.event(session);self.assertEqual(account.get()['balance'],4500)
        other_id,other=self.checkout('popular','checkout-fixture-0002');self.paid(other)
        apply=account.apply_purchase
        def interrupted(*args):apply(*args);raise RuntimeError('after-ledger')
        with patch.object(account,'apply_purchase',side_effect=interrupted):self.assertEqual(self.event(other).status_code,500)
        self.event(other);self.assertEqual(account.get()['balance'],12000)

if __name__=='__main__':unittest.main()
