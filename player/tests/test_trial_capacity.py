import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
import account
import app
import limits
from tenancy import visitor


class TrialCapacityTests(unittest.TestCase):
    def setUp(self):
        self.root=tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.patch=patch.dict(os.environ, {
            'PANELPLAY_MODE':'hosted','PANELPLAY_PUBLIC_URL':'https://panel.example.test',
            'PANELPLAY_DATA_DIR':self.root.name,'PANELPLAY_SESSION_SECRET':'s'*40,
            'PANELPLAY_ADMIN_PASSWORD':'example-admin-not-real',
            'OPENAI_API_KEY':'unused-in-these-tests','PANELPLAY_WELCOME_CREDITS':'600',
            'PANELPLAY_OPS_TOKEN':'x'*40},clear=True)
        self.patch.start();self.addCleanup(self.patch.stop)

    def admit(self,job,count=1,*,balance=600,purchased=0,owner=None):
        return limits.admit(job,count,owner=owner or job,cost=count*300,
                            balance=balance,purchased=purchased)

    def test_trial_cannot_take_paid_capacity(self):
        for n in range(3):
            name=f'trial-{n}';self.assertEqual(self.admit(name,2),0);limits.finish(name,2)
        with self.assertRaisesRegex(ValueError,'Free drawing is paused'):self.admit('free-overflow')
        for n in range(24):
            name=f'paid-{n}';self.assertEqual(self.admit(name,balance=900,purchased=300),300);limits.finish(name,1)
        with self.assertRaisesRegex(ValueError,'Today.s drawing allowance'):self.admit('paid-overflow',balance=900,purchased=300)
        counts=limits.snapshot()
        self.assertEqual((counts['submittedPages'],counts['freeSubmittedPages'],counts['completedPages']),(30,6,30))

    def test_queue_reserves_slots_and_undo_restores_admission(self):
        self.admit('a',owner='one')
        with self.assertRaisesRegex(ValueError,'already have'):self.admit('another',owner='one')
        self.admit('b')
        with self.assertRaisesRegex(ValueError,'Free drawing is paused'):self.admit('c')
        self.assertEqual(self.admit('paid',balance=300,purchased=300),300)
        limits.finish('paid',undo=True)
        self.assertEqual(limits.snapshot()['submittedPages'],2)
        limits.finish('b',0)
        self.assertEqual(limits.snapshot()['failedPages'],1)

    def test_purchased_refund_returns_credits_exactly_once(self):
        with visitor('a'*32):
            account.apply_purchase('o1',3000,'Stripe')
            self.assertEqual(account.get()['balance'],3600)
            account.reserve('job','story',2,'Comic',paid_credits=300)
            self.assertEqual(account.purchased_available(account.get()),2700)
            account.settle('job',1);account.settle('job',1)
            self.assertEqual(account.get()['balance'],3300)
            self.assertEqual(account.purchased_available(account.get()),3000)
            account.apply_purchase('o1',0,'Stripe')
            self.assertEqual(account.get()['balance'],300)
            self.assertEqual(account.purchased_available(account.get()),0)

    def test_legacy_day_is_not_reset_at_rollout(self):
        date=limits.snapshot()['utcDate']
        target=Path(self.root.name)/'generation-limits.json'
        target.write_text(json.dumps({'date':date,'submittedPages':29,'pending':[]}))
        with self.assertRaisesRegex(ValueError,'Free drawing is paused'):self.admit('free')
        self.assertEqual(self.admit('paid',balance=300,purchased=300),300)
        with self.assertRaises(ValueError):self.admit('extra',balance=300,purchased=300)

    def test_ops_requires_private_token(self):
        with app.create_app().test_client() as client:
            host=os.environ['PANELPLAY_PUBLIC_URL']
            self.assertEqual(client.get('/api/ops/summary',base_url=host).status_code,404)
            summary=client.get('/api/ops/summary',base_url=host,headers={'Authorization':'Bearer '+'x'*40})
            self.assertEqual(summary.status_code,200)
            self.assertEqual(summary.json['pendingJobs'],0)
            self.assertNotIn('jobs',summary.json)
            self.assertNotIn('owner',summary.json)
