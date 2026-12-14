"""Hosted email ownership checks. Codes never appear in URLs, logs or the database."""
import hashlib
import hmac
import os
import re
import secrets
import time

from flask import abort, jsonify, request
import requests

import auth
from tenancy import hosted

TTL = 600
COOLDOWN = 60
MAX_TRIES = 5
# A password-authenticated pending session is only for finishing sign-in.
# Keep support and privacy requests reachable even if email delivery fails.
PENDING_ALLOWED = frozenset({
    'send_email_code', 'verify_email_code', 'auth_logout',
    'submit_feedback', 'account_deletion_request',
})


def required():
    return hosted() and os.getenv('PANELPLAY_EMAIL_VERIFICATION', 'disabled').strip().lower() == 'required'


def verified(db, user):
    # Google stores a subject only after checking its ID token and email_verified claim.
    return bool(db.execute("""
        SELECT 1 FROM verified_emails WHERE user_id=? AND email=?
        UNION ALL
        SELECT 1 FROM oauth_identities WHERE provider='google' AND user_id=? AND email=?
        LIMIT 1
    """, (user['id'], user['email'], user['id'], user['email'])).fetchone())


def guard(user):
    if not required() or request.endpoint is None or request.endpoint in PENDING_ALLOWED:
        return None
    with auth.database() as db:
        if verified(db, user):
            return None
    return jsonify(code='email_verification_required',
                   error='Verify your email to finish signing in.'), 403


def _digest(*parts):
    key = os.environ['PANELPLAY_SESSION_SECRET'].encode()
    return hmac.new(key, '\0'.join(parts).encode(), hashlib.sha256).hexdigest()


def _account():
    if not required():
        abort(404)
    user = auth.current_user()
    if not user:
        abort(401)
    return user


def _deliver(address, code, nonce):
    key = os.getenv('RESEND_API_KEY', '').strip()
    sender = os.getenv('PANELPLAY_EMAIL_FROM', '').strip()
    if not key or not sender:
        return False
    try:
        response = requests.post('https://api.resend.com/emails',
            headers={'Authorization':'Bearer ' + key, 'Idempotency-Key':'panelplay-verification-' + nonce},
            json={'from':sender, 'to':[address], 'subject':'Verify your PanelPlay email',
                  'text':f'Your PanelPlay verification code is {code}. It expires in 10 minutes.\n\n'
                         'Enter this code only in PanelPlay. Never share it. '
                         'If you did not request it, ignore this email.'},
            timeout=(3, 8), allow_redirects=False)
        return response.status_code in (200, 201) and bool(response.json().get('id'))
    except (requests.RequestException, ValueError, AttributeError):
        return False


def send():
    user = _account()
    uid, address = user['id'], user['email']
    if not auth.EMAIL.fullmatch(address) or re.search(r'[,;<>\x00-\x1f\x7f]', address):
        abort(400, description='Please use a valid individual email address.')
    now = int(time.time())
    ip = _digest('mail-ip', request.remote_addr or 'unknown')
    nonce = secrets.token_hex(16)
    code = f'{secrets.randbelow(1_000_000):06d}'
    digest = _digest('mail-code', uid, address, nonce, code)
    with auth.database() as db:
        db.execute('BEGIN IMMEDIATE')
        if verified(db, user):
            abort(409, description='Your email is already verified. Refresh the page.')
        db.execute('DELETE FROM email_sends WHERE created<=?', (now - 86400,))
        db.execute('DELETE FROM email_codes WHERE expires<=?', (now,))
        recent = db.execute('SELECT MAX(created) FROM email_sends WHERE user_id=?', (uid,)).fetchone()[0]
        if recent is not None and now - recent < COOLDOWN:
            seconds = COOLDOWN - (now - recent)
            return jsonify(error=f'Wait {seconds} seconds before requesting another code.',
                           retryAfter=seconds), 429, {'Retry-After':str(seconds)}
        counts = db.execute("""SELECT COUNT(*),
            COUNT(CASE WHEN user_id=? AND created>? THEN 1 END),
            COUNT(CASE WHEN source=? AND created>? THEN 1 END) FROM email_sends""",
            (uid, now-3600, ip, now-3600)).fetchone()
        if counts[0] >= 90 or counts[1] >= 4 or counts[2] >= 30:
            abort(429, description='Too many verification emails. Please try again later.')
        db.execute('INSERT INTO email_sends VALUES (?,?,?)', (uid, ip, now))
        db.execute('INSERT OR REPLACE INTO email_codes VALUES (?,?,?,?,?)',
                   (uid, nonce, digest, now + TTL, MAX_TRIES))
    # Network I/O must never hold the auth database or workspace lock.
    if not _deliver(address, code, nonce):
        with auth.database() as db:
            db.execute('DELETE FROM email_codes WHERE user_id=? AND nonce=?', (uid, nonce))
        abort(503, description='We could not send a verification email. Try again in a minute or connect Google in Account.')
    return jsonify(sent=True, expiresIn=TTL, retryAfter=COOLDOWN)


def verify():
    user = _account()
    body = request.get_json(silent=True)
    code = body.get('code') if isinstance(body, dict) else None
    if not isinstance(code, str) or not re.fullmatch(r'[0-9]{6}', code):
        raise ValueError('Enter the six digits from your email.')
    uid, address = user['id'], user['email']
    now = int(time.time())
    with auth.database() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM email_codes WHERE user_id=?', (uid,)).fetchone()
        if not row or row['expires'] <= now or verified(db, user):
            db.execute('DELETE FROM email_codes WHERE user_id=?', (uid,))
            return jsonify(error='This code has expired or was already used. Request a new code.'), 400
        expected = _digest('mail-code', uid, address, row['nonce'], code)
        if not hmac.compare_digest(row['digest'], expected):
            # Return instead of raising: an exception would roll back the attempt counter.
            if row['remaining'] <= 1:
                db.execute('DELETE FROM email_codes WHERE user_id=?', (uid,))
                return jsonify(error='Too many incorrect attempts. Request a new code.'), 429
            db.execute('UPDATE email_codes SET remaining=remaining-1 WHERE user_id=?', (uid,))
            return jsonify(error='Incorrect verification code. Use the most recent email.'), 400
        db.execute('DELETE FROM email_codes WHERE user_id=?', (uid,))
        db.execute('INSERT OR REPLACE INTO verified_emails VALUES (?,?,?)', (uid, address, now))
    return jsonify(auth.status())


def install(app):
    if hosted() and os.getenv('PANELPLAY_EMAIL_VERIFICATION', 'disabled').strip().lower() not in ('required', 'disabled'):
        raise ValueError('PANELPLAY_EMAIL_VERIFICATION must be required or disabled.')
    if required():
        sender = os.getenv('PANELPLAY_EMAIL_FROM', '').strip()
        address = re.fullmatch(r'(?:[^<>\r\n]+<([^<>]+)>|([^<>]+))', sender)
        if not os.getenv('RESEND_API_KEY', '').strip():
            raise ValueError('Set RESEND_API_KEY before requiring email verification.')
        if not address or not auth.EMAIL.fullmatch(address[1] or address[2]) or re.search(r'[,;\r\n]', sender):
            raise ValueError('Set PANELPLAY_EMAIL_FROM to one verified sender before requiring email verification.')
    app.add_url_rule('/api/auth/email/send', 'send_email_code', send, methods=['POST'])
    app.add_url_rule('/api/auth/email/verify', 'verify_email_code', verify, methods=['POST'])
