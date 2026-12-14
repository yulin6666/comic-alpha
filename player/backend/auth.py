"""Email/password accounts and revocable server-side login sessions."""
from datetime import timedelta
from contextlib import contextmanager
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
import uuid
from urllib.parse import urlsplit
from flask import abort,g,has_request_context,jsonify,request,session
from werkzeug.security import generate_password_hash,check_password_hash
from paths import data_root
from tenancy import hosted,OWNER,visitor
import storage

EMAIL=re.compile(r'[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s.]{2,63}')
LIFETIME=30*86400


@contextmanager
def database():
    root=data_root();root.mkdir(parents=True,exist_ok=True)
    connection=sqlite3.connect(root/'auth.sqlite',timeout=15)
    (root/'auth.sqlite').chmod(0o600)
    connection.row_factory=sqlite3.Row
    connection.execute('PRAGMA foreign_keys=ON')
    connection.executescript('''
        CREATE TABLE IF NOT EXISTS users (
          id TEXT PRIMARY KEY,email TEXT NOT NULL UNIQUE,password_hash TEXT NOT NULL,
          workspace TEXT NOT NULL UNIQUE,created INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS verified_emails (
          user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
          email TEXT NOT NULL,verified_at INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS email_codes (
          user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
          nonce TEXT NOT NULL,digest TEXT NOT NULL,expires INTEGER NOT NULL,remaining INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS email_sends (
          user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          source TEXT NOT NULL,created INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS login_sessions (
          token_hash TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS deletion_requests (
          user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
          request_id TEXT NOT NULL UNIQUE,requested_at INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS auth_attempts (identity TEXT NOT NULL,created INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS oauth_identities (
          provider TEXT NOT NULL,subject TEXT NOT NULL,user_id TEXT NOT NULL REFERENCES users(id),email TEXT NOT NULL,
          PRIMARY KEY(provider,subject),UNIQUE(user_id,provider));
        CREATE TABLE IF NOT EXISTS google_flows (
          state_hash TEXT PRIMARY KEY,binding_hash TEXT NOT NULL,nonce TEXT NOT NULL,verifier TEXT NOT NULL,
          redirect_uri TEXT NOT NULL,target_user TEXT,return_to TEXT NOT NULL,expires INTEGER NOT NULL);
    ''')
    try:
        with connection:yield connection
    finally:connection.close()


def find_user(identity=None,*,email=None,workspace=None):
    key,value=('email',email) if email is not None else ('workspace',workspace) if workspace is not None else ('id',identity)
    with database() as db:row=db.execute(f'SELECT * FROM users WHERE {key}=?',(value,)).fetchone()
    return dict(row) if row else None


def current_user():
    if not has_request_context():return None
    if hasattr(g,'user'):return g.user
    token=session.get('auth_sid')
    if not isinstance(token,str):return None
    with database() as db:
        row=db.execute('SELECT users.* FROM users JOIN login_sessions ON users.id=login_sessions.user_id WHERE token_hash=? AND expires>?',
                       (hashlib.sha256(token.encode()).hexdigest(),int(time.time()))).fetchone()
    return dict(row) if row else None


def csrf_token():
    if 'csrf' not in session:session['csrf']=secrets.token_urlsafe(32)
    return session['csrf']


def check_csrf():
    supplied=request.headers.get('X-CSRF-Token') or request.form.get('csrf','')
    if not isinstance(supplied,str) or not supplied or not hmac.compare_digest(supplied,session.get('csrf','')):
        abort(403,description='This page has expired. Refresh it and try again.')


def allow_attempt():
    identity=hashlib.sha256((request.remote_addr or '').encode()).hexdigest()
    with storage.LOCK,database() as db:
        cutoff=int(time.time())-300;db.execute('DELETE FROM auth_attempts WHERE created<?',(cutoff,))
        if db.execute('SELECT COUNT(*) FROM auth_attempts WHERE identity=?',(identity,)).fetchone()[0]>=30:
            abort(429,description='Too many attempts. Try again in 5 minutes.')
        db.execute('INSERT INTO auth_attempts VALUES (?,?)',(identity,int(time.time())))


def password(value):
    if not isinstance(value,str) or not 12<=len(value)<=256:
        raise ValueError('Use a password between 12 and 256 characters.')
    return value


def establish(user):
    old=session.get('auth_sid');token=secrets.token_urlsafe(32)
    with database() as db:
        if old:db.execute('DELETE FROM login_sessions WHERE token_hash=?',(hashlib.sha256(old.encode()).hexdigest(),))
        db.execute('DELETE FROM login_sessions WHERE expires<=?',(int(time.time()),))
        db.execute('INSERT INTO login_sessions VALUES (?,?,?)',
                   (hashlib.sha256(token.encode()).hexdigest(),user['id'],int(time.time())+LIFETIME))
    session.clear();session.update(auth_sid=token,csrf=secrets.token_urlsafe(32));session.permanent=True
    # Restoring a workspace by recovery key is not a fresh Google sign-in.
    if request.endpoint == 'google_callback':
        session['google_verified_at'] = int(time.time())
    g.user=user


def public_user(user):
    if not user:return None
    import account
    with visitor(user['workspace']):name=account.get()['name']
    import email_verification
    with database() as db:
        verified = email_verification.verified(db, user)
        linked=db.execute("SELECT 1 FROM oauth_identities WHERE user_id=? AND provider='google'",(user['id'],)).fetchone()
    return {'id':user['id'],'email':user['email'],'name':name,'hasPassword':bool(user['password_hash']),'googleLinked':bool(linked),
            'emailVerified':verified, 'emailVerificationRequired':email_verification.required() and not verified}


def status():
    user=current_user()
    with database() as db:local_setup=not hosted() and db.execute('SELECT COUNT(*) FROM users').fetchone()[0]==0
    return {'authenticated':bool(user),'user':public_user(user),'csrfToken':csrf_token(),'localSetupPending':local_setup}


def register(body):
    allow_attempt()
    if not isinstance(body,dict):raise ValueError('Enter your name, email and password.')
    email=body.get('email','');name=body.get('name','')
    if not isinstance(email,str) or len(email.strip())>254 or not EMAIL.fullmatch(email.strip()):raise ValueError('Enter a valid email address.')
    email=email.strip().casefold();secret=password(body.get('password'))
    if not isinstance(name,str) or not 1<=len(name.strip())<=30:raise ValueError('Display name must contain 1–30 characters.')
    user=create_user(email,name.strip(),generate_password_hash(secret,method='scrypt:32768:8:3'))
    establish(user)
    return status()


def create_user(email,name,hashed,google_subject=None):
    identity=uuid.uuid4().hex
    legacy=session.get('visitor')
    with storage.LOCK,database() as db:
        if db.execute('SELECT 1 FROM users WHERE email=?',(email,)).fetchone():
            abort(409,description='This email already has an account. Sign in to continue.')
        first_local=not hosted() and db.execute('SELECT COUNT(*) FROM users').fetchone()[0]==0
        workspace='local' if first_local else identity
        if hosted() and isinstance(legacy,str) and re.fullmatch(r'[a-f0-9]{32}',legacy) and (data_root()/'visitors'/legacy/'player-account.json').is_file():
            if db.execute('SELECT 1 FROM users WHERE workspace=?',(legacy,)).fetchone():
                abort(409,description='This workspace is already linked to an account. Sign in to continue.')
            workspace=legacy
        db.execute('INSERT INTO users VALUES (?,?,?,?,?)',(identity,email,hashed,workspace,int(time.time())))
        if google_subject:db.execute("INSERT INTO oauth_identities VALUES ('google',?,?,?)",(google_subject,identity,email))
        import account
        with visitor(workspace):
            existed=account.path().exists();value=account.get()
            # The first local account binds existing files in place, preserving
            # balances, purchases, photos, comic versions and source snapshots.
            if not existed:value['name']=name.strip();storage.atomic_json(account.path(),value)
    return find_user(identity)


def login(body):
    allow_attempt()
    email=body.get('email','') if isinstance(body,dict) else ''
    secret=body.get('password','') if isinstance(body,dict) else ''
    user=find_user(email=email.strip().casefold()) if isinstance(email,str) else None
    if not isinstance(secret,str) or len(secret)>256 or not user or not check_password_hash(user['password_hash'],secret):
        abort(401,description='Email or password is incorrect.')
    establish(user);return status()


def logout():
    token=session.get('auth_sid')
    if isinstance(token,str):
        with database() as db:db.execute('DELETE FROM login_sessions WHERE token_hash=?',(hashlib.sha256(token.encode()).hexdigest(),))
    session.clear();g.user=None
    return {'authenticated':False,'csrfToken':csrf_token()}


def change_password(body):
    user=current_user()
    if not user:abort(401)
    if not isinstance(body,dict) or not isinstance(body.get('currentPassword'),str) or not check_password_hash(user['password_hash'],body['currentPassword']):
        raise ValueError('Current password is incorrect.')
    set_password(user,password(body.get('newPassword')))
    establish(find_user(user['id']));return status()


def set_password(user,value):
    hashed=generate_password_hash(password(value),method='scrypt:32768:8:3')
    with database() as db:
        db.execute('UPDATE users SET password_hash=? WHERE id=?',(hashed,user['id']))
        db.execute('DELETE FROM login_sessions WHERE user_id=?',(user['id'],))


def deletion_status():
    """One review request per authenticated account, never per client-supplied workspace."""
    user = current_user()
    if not user or not hosted():
        return None
    with database() as db:
        row = db.execute('SELECT request_id, requested_at FROM deletion_requests WHERE user_id=?',
                         (user['id'],)).fetchone()
    return {'requiresPassword': bool(user['password_hash']),
            'pending': {'id':row['request_id'], 'requestedAt':row['requested_at']} if row else None}


def change_deletion_request(body, *, withdraw=False):
    user = current_user()
    if not user:
        abort(401)
    if not hosted():
        abort(404)
    if not isinstance(body, dict) or body.get('confirmation') != ('CANCEL' if withdraw else 'DELETE'):
        raise ValueError('Type the confirmation word exactly as shown.')
    allow_attempt()
    if user['password_hash']:
        secret = body.get('password')
        if not isinstance(secret, str) or len(secret) > 256 or not check_password_hash(user['password_hash'], secret):
            raise ValueError('Current password is incorrect.')
    elif not 0 <= time.time() - session.get('google_verified_at', 0) < 600:
        abort(403, description='Sign out and sign back in with Google, then try again within 10 minutes.')

    # Verify that a concurrent sign-out/password change has not revoked this session.
    # Never touch the workspace, recovery key, jobs, Stripe orders or credit ledger here.
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        sid = hashlib.sha256(session['auth_sid'].encode()).hexdigest()
        if not db.execute('SELECT 1 FROM login_sessions WHERE token_hash=? AND user_id=? AND expires>?',
                          (sid, user['id'], int(time.time()))).fetchone():
            abort(401, description='Sign in again before continuing.')
        if withdraw:
            identifier = body.get('requestId')
            if not isinstance(identifier, str) or not db.execute(
                    'DELETE FROM deletion_requests WHERE user_id=? AND request_id=?',
                    (user['id'], identifier)).rowcount:
                abort(409, description='The request has changed. Refresh your profile.')
        else:
            db.execute('INSERT INTO deletion_requests (user_id,request_id,requested_at) VALUES (?,?,?) '
                       'ON CONFLICT(user_id) DO NOTHING', (user['id'], uuid.uuid4().hex, int(time.time())))
    return deletion_status()


def pending_deletions():
    with database() as db:
        return db.execute("""SELECT users.workspace, deletion_requests.request_id,
                            datetime(deletion_requests.requested_at, 'unixepoch') AS submitted
                            FROM deletion_requests JOIN users ON users.id = deletion_requests.user_id
                            ORDER BY deletion_requests.requested_at""").fetchall()


def install(app):
    import email_verification
    email_verification.install(app)
    if hosted():secret=os.environ['PANELPLAY_SESSION_SECRET']
    else:
        path=data_root()/'.auth-session-secret';path.parent.mkdir(parents=True,exist_ok=True)
        if not path.exists():
            try:
                with path.open('x') as stream:stream.write(secrets.token_hex(32))
                path.chmod(0o600)
            except FileExistsError:pass
        secret=path.read_text().strip()
    app.secret_key=secret
    from hosted_settings import public_url
    origin=public_url() if hosted() else ''
    app.config.update(SESSION_COOKIE_NAME='panelplay_session',SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SECURE=hosted() and urlsplit(origin).scheme=='https',
                      SESSION_COOKIE_SAMESITE='Lax',PERMANENT_SESSION_LIFETIME=timedelta(days=30))

    @app.before_request
    def account_guard():
        path=request.path
        if path.startswith(('/static/','/admin')) or path=='/api/health':return None
        # These GETs contain only curated, public marketing content. Do not set
        # session cookies or read account data just because a crawler visits.
        if request.method in {'GET','HEAD'} and request.endpoint in {
            'home','search_catalog','search_story','search_guide','search_examples',
            'search_photos','search_indexnow','search_robots','search_sitemap'
        }:
            return None
        if path=='/api/ops/summary' and request.method in {'GET','HEAD'}:return None
        if path=='/api/payments/webhook' and request.method=='POST':return None
        user=current_user();g.user=user
        if user:g.owner_token=OWNER.set(user['workspace'])
        public_read=(path in {'/','/access','/login','/register','/api/config','/api/auth/me','/api/catalog','/api/episode','/api/payments/config','/auth/google/callback'}
                     or path.startswith(('/api/episode/pages/','/api/stories/'))) and request.method in {'GET','HEAD'}
        public_auth=path in {'/api/auth/register','/api/auth/login','/api/auth/recover','/api/auth/google/start','/api/privacy/report'} and request.method=='POST'
        if not public_read and not public_auth and not user:
            return jsonify(error='Sign in to continue.',loginUrl='/#login'),401
        if request.method not in {'GET','HEAD','OPTIONS'}:check_csrf()
        if path.endswith('/rewrite'):abort(404)
        if user and not (public_read or public_auth):return email_verification.guard(user)

    @app.teardown_request
    def clear_account_owner(_error):
        token=g.pop('owner_token',None)
        if token is not None:OWNER.reset(token)
