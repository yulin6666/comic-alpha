"""Small private inbox for third-party likeness and content rights reports."""
from contextlib import closing
import hashlib
import hmac
import os
import re
import sqlite3
import time
import uuid

from flask import abort, request, session
from paths import data_root
from storage import now

EMAIL = re.compile(r'[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s.]{2,63}')
ID = re.compile(r'[a-f0-9]{32}')


def database():
    root = data_root()
    root.mkdir(parents=True, exist_ok=True)
    path = root / 'privacy-reports.sqlite'
    connection = sqlite3.connect(path, timeout=15)
    path.chmod(0o600)
    connection.row_factory = sqlite3.Row
    connection.execute('''CREATE TABLE IF NOT EXISTS privacy_reports (
        id TEXT PRIMARY KEY, created INTEGER NOT NULL, created_at TEXT NOT NULL,
        email TEXT NOT NULL, details TEXT NOT NULL, sender TEXT NOT NULL, closed INTEGER)''')
    return connection


def submit(body):
    if not isinstance(body, dict) or set(body) != {'email', 'details'}:
        raise ValueError('Enter a contact email and a short description.')
    email, details = body['email'], body['details']
    if not isinstance(email,str) or not EMAIL.fullmatch(email.strip()) or not isinstance(details,str) or not 10 <= len(details.strip()) <= 1500:
        raise ValueError('Enter a valid contact email and describe the issue in 10–1,500 characters.')
    stamp = int(time.time())
    sender = hmac.new(os.environ.get('PANELPLAY_SESSION_SECRET','local-privacy-inbox').encode(),
                      (request.remote_addr or 'unknown').encode(),hashlib.sha256).hexdigest()
    if session.get('privacy_report_at',0) > stamp-300:
        abort(429,description='Please wait a few minutes before submitting another report.')
    identity = uuid.uuid4().hex
    with closing(database()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        if (db.execute('SELECT COUNT(*) FROM privacy_reports WHERE created>=?',(stamp-86400,)).fetchone()[0] >= 35
            or db.execute('SELECT COUNT(*) FROM privacy_reports WHERE sender=? AND created>=?',(sender,stamp-3600)).fetchone()[0] >= 12):
            abort(429,description='Too many reports. Please try again later.')
        db.execute('INSERT INTO privacy_reports VALUES (?,?,?,?,?,?,NULL)',
                   (identity,stamp,now(),email.strip(),details.strip(),sender))
    session['privacy_report_at'] = stamp
    return {'received':True,'reference':identity}


def pending():
    with closing(database()) as db:
        return [dict(row) for row in db.execute('''SELECT id, created_at AS createdAt, email, details
            FROM privacy_reports WHERE closed IS NULL ORDER BY created DESC LIMIT 150''')]


def resolve(identity):
    if not ID.fullmatch(identity):
        abort(404)
    with closing(database()) as db, db:
        if db.execute('UPDATE privacy_reports SET closed=? WHERE id=? AND closed IS NULL',
                      (int(time.time()),identity)).rowcount != 1:
            abort(404)
