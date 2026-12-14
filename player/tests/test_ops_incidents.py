"""Flask and generation integration tests, with no live provider calls."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
import app
import email_verification
import generation
import google_login
import ops_incidents
import stripe


class OperationalIncidents(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        env = patch.dict(os.environ, {
            'PANELPLAY_DATA_DIR': tmp.name, 'PANELPLAY_MODE': 'hosted',
            'PANELPLAY_PUBLIC_URL': 'http://localhost', 'PANELPLAY_STRIPE_MODE':'disabled',
            'PANELPLAY_SESSION_SECRET': 's' * 40, 'PANELPLAY_ADMIN_PASSWORD': 'admin-password-test',
            'OPENAI_API_KEY': 'example-only', 'PANELPLAY_OPS_TOKEN': 'm' * 40,
            'PANELPLAY_EMAIL_VERIFICATION': 'required', 'RESEND_API_KEY': 'not-a-real-key',
            'PANELPLAY_EMAIL_FROM': 'PanelPlay <verify@example.test>',
            'GOOGLE_CLIENT_ID': 'id.apps.googleusercontent.com', 'GOOGLE_CLIENT_SECRET': 'stub',
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.app = app.create_app()
        self.client = self.app.test_client()

    def post(self, url, body):
        csrf = self.client.get('/api/config').json['csrfToken']
        return self.client.post(url, json=body, headers={'X-CSRF-Token':csrf})

    def counters(self, client=None):
        response = (client or self.client).get('/api/ops/summary', headers={'Authorization':'Bearer ' + 'm' * 40})
        self.assertEqual(response.status_code, 200)
        return response.json['incidentCounters']

    def test_request_only_unexpected_status_with_no_private_details(self):
        self.assertEqual(self.client.get('/api/ops/summary').status_code, 404)
        self.assertEqual(self.post('/api/auth/register', {'email':'wrong'}).status_code, 400)
        with patch.object(app.featured, 'public_catalog', side_effect=RuntimeError('private@example.test')):
            self.assertEqual(self.client.get('/api/catalog?token=supersecret').status_code, 500)
        counters = self.counters(self.app.test_client())
        self.assertEqual(set(counters), {'request_5xx'})
        self.assertEqual(counters['request_5xx']['total'], 1)
        self.assertNotIn('supersecret', json.dumps(counters))
        self.assertNotIn('private@example.test', json.dumps(counters))
        disk = (self.path / 'ops-incidents.sqlite').read_bytes()
        self.assertNotIn(b'private@example.test', disk)
        self.assertNotIn(b'supersecret', disk)

    def test_resend_failure_is_specialized_and_not_double_counted(self):
        self.assertEqual(self.post('/api/auth/register', {'email':'reader@example.test',
            'name':'Reader', 'password':'long-password-local'}).status_code, 201)
        with patch.object(email_verification, '_deliver', return_value=False):
            self.assertEqual(self.post('/api/auth/email/send', {}).status_code, 503)
        counters = self.counters()
        self.assertEqual(set(counters), {'action_email'})
        self.assertEqual(counters['action_email']['total'], 1)

    def test_google_transient_callback_but_not_cancel_or_unbound_failure(self):
        self.assertEqual(self.client.get('/auth/google/callback?error=server_error').status_code, 302)
        with patch.object(google_login, 'consume', return_value={'target_user':None}):
            self.assertEqual(self.client.get('/auth/google/callback?error=access_denied').status_code, 302)
            self.assertEqual(self.client.get('/auth/google/callback?error=temporarily_unavailable').status_code, 302)
        counters = self.counters()
        self.assertEqual(set(counters), {'action_google'})
        self.assertEqual(counters['action_google']['total'], 1)

    def test_stripe_transient_but_not_card_decline(self):
        hook = '/api/payments/webhook'
        with patch.object(app.payments, 'webhook', side_effect=stripe.CardError('private', 'card', 'declined')):
            self.assertEqual(self.client.post(hook).status_code, 503)
        with patch.object(app.payments, 'webhook', side_effect=stripe.APIConnectionError('upstream-secret')):
            self.assertEqual(self.client.post(hook).status_code, 503)
        counters = self.counters()
        self.assertEqual(set(counters), {'action_stripe'})
        self.assertEqual(counters['action_stripe']['total'], 1)

    def test_background_generation_failure_is_observed(self):
        manifest = {'job':{'pages':[0], 'completed':0}, 'creditMode':'none'}
        with patch.object(generation, 'load', return_value=manifest), patch.object(generation, 'save'), \
             patch.object(generation, 'render_page', side_effect=RuntimeError('secret photo info')):
            generation.run('not-recorded', 'not-recorded', {})
        counters = self.counters()
        self.assertEqual(set(counters), {'generation_error'})
        self.assertEqual(counters['generation_error']['total'], 1)

    def test_unknown_categories_do_not_get_persisted(self):
        ops_incidents.record('private@example.test')
        self.assertEqual(self.counters(), {})


if __name__ == '__main__':
    unittest.main()
