"""Google web OAuth + verified OpenID identity, integrated with existing accounts."""
import hashlib
import hmac
import logging
from functools import partial
import os
from pathlib import Path
import re
import secrets
import time
from urllib.parse import urlsplit,parse_qs,urlencode
from dotenv import load_dotenv
from flask import abort,redirect,request,session,current_app,has_request_context
from google_auth_oauthlib.flow import Flow
from google.oauth2 import id_token
from google.auth.transport.requests import Request as GoogleRequest
from werkzeug.security import check_password_hash
import auth
import ops_incidents
import storage
from tenancy import hosted
from hosted_settings import request_public_url, google_origins

load_dotenv(Path(__file__).resolve().parents[1]/'.env.google',override=False)
SCOPES=['openid','https://www.googleapis.com/auth/userinfo.email','https://www.googleapis.com/auth/userinfo.profile']
CALLBACK='/auth/google/callback'
MESSAGES={
 'unavailable':'Google sign-in is temporarily unavailable. You can continue with email.',
 'expired':'This Google sign-in attempt has expired. Please try again.',
 'canceled':'Google sign-in was canceled. You can try again or continue with email.',
 'failed':'Google sign-in could not be completed. Please try again.',
 'link_required':'This email already has an account. Sign in with your password, then connect Google in Account to keep your comics and credits.',
 'different_email':'Choose the Google account with the same email address as your PanelPlay account.',
 'already_linked':'This Google account is already connected to another account.',
}
class LoginError(ValueError):pass

def enabled():
    configured=bool(os.getenv('GOOGLE_CLIENT_ID','').strip() and os.getenv('GOOGLE_CLIENT_SECRET','').strip())
    return configured and (not hosted() or not has_request_context() or request_public_url() in google_origins())
def public_config():return {'googleEnabled':enabled(),'oauthError':MESSAGES.get(session.pop('oauth_error',None))}
def digest(value):return hashlib.sha256(value.encode()).hexdigest()

def return_path(value):
    if not isinstance(value,str):return '/#works'
    parsed=urlsplit(value)
    if parsed.scheme or parsed.netloc or parsed.path not in {'','/'} or not re.fullmatch(r'(?:cast(?:/[a-z0-9-]+)?|works|work/[A-Za-z0-9_-]+|coins|profile)',parsed.fragment):return '/#works'
    query=parse_qs(parsed.query)
    if query.get('checkout',[''])[0] in {'success','canceled'} and re.fullmatch(r'[a-f0-9]{32}',query.get('order',[''])[0]):
        return '/?'+urlencode({'checkout':query['checkout'][0],'order':query['order'][0]})+'#'+parsed.fragment
    return '/#'+parsed.fragment

def flow(redirect_uri,verifier):
    config={'web':{'client_id':os.getenv('GOOGLE_CLIENT_ID',''),'client_secret':os.getenv('GOOGLE_CLIENT_SECRET',''),
            'auth_uri':'https://accounts.google.com/o/oauth2/v2/auth','token_uri':'https://oauth2.googleapis.com/token'}}
    return Flow.from_client_config(config,scopes=SCOPES,redirect_uri=redirect_uri,code_verifier=verifier)

def start(body):
    if not enabled():abort(503,description=MESSAGES['unavailable'])
    if not isinstance(body,dict):raise ValueError('Choose a sign-in option.')
    auth.allow_attempt();user=auth.current_user();target=None
    if body.get('link'):
        if not user:abort(401,description='Sign in before connecting Google.')
        value=body.get('currentPassword','')
        if not isinstance(value,str) or len(value)>256 or not check_password_hash(user['password_hash'],value):
            raise ValueError('Enter your current PanelPlay password to connect Google.')
        target=user['id']
    elif user:
        raise ValueError('Sign out before signing in to another account.')
    state=secrets.token_urlsafe(32);nonce=secrets.token_urlsafe(32);verifier=secrets.token_urlsafe(64)
    binding=session.setdefault('google_binding',secrets.token_urlsafe(32))
    origin=request_public_url() if hosted() else request.host_url.rstrip('/')
    callback=origin+CALLBACK
    url,_=flow(callback,verifier).authorization_url(state=state,nonce=nonce,access_type='online',prompt='select_account')
    with auth.database() as db:
        db.execute('DELETE FROM google_flows WHERE expires<=?',(int(time.time()),))
        db.execute('INSERT INTO google_flows VALUES (?,?,?,?,?,?,?,?)',
                   (digest(state),digest(binding),nonce,verifier,callback,target,return_path(body.get('returnTo')),int(time.time())+600))
    return {'url':url}

def consume():
    state=request.args.get('state','');binding=session.get('google_binding','')
    if not re.fullmatch(r'[A-Za-z0-9_-]{43}',state) or not binding:raise LoginError('expired')
    with storage.LOCK,auth.database() as db:
        row=db.execute('SELECT * FROM google_flows WHERE state_hash=?',(digest(state),)).fetchone()
        if not row or row['expires']<=time.time() or not hmac.compare_digest(row['binding_hash'],digest(binding)):
            raise LoginError('expired')
        # Consume before the network request. No callback replay, including failure.
        db.execute('DELETE FROM google_flows WHERE state_hash=?',(digest(state),))
    return dict(row)

def verified_claims(pending):
    code=request.args.get('code','')
    if not isinstance(code,str) or not code or len(code)>4096:raise LoginError('failed')
    token=flow(pending['redirect_uri'],pending['verifier']).fetch_token(code=code,timeout=20)
    encoded=token.get('id_token')
    if not isinstance(encoded,str):raise LoginError('failed')
    # google-auth checks the Google signature, issuer, audience and token times.
    # Authentication tokens are used in memory only, never saved to cookies/DB.
    claims=id_token.verify_oauth2_token(encoded,partial(GoogleRequest(),timeout=20),os.environ['GOOGLE_CLIENT_ID'])
    if not isinstance(claims,dict) or not isinstance(claims.get('nonce'),str) or not hmac.compare_digest(claims['nonce'],pending['nonce']):
        raise LoginError('failed')
    email=claims.get('email','');subject=claims.get('sub','')
    if claims.get('email_verified') is not True and claims.get('email_verified')!='true':raise LoginError('failed')
    if not isinstance(email,str) or len(email)>254 or not auth.EMAIL.fullmatch(email):raise LoginError('failed')
    if not isinstance(subject,str) or not re.fullmatch(r'[!-~]{1,255}',subject):raise LoginError('failed')
    return claims

def resolve(claims,target=None):
    email=claims['email'].strip().casefold();subject=claims['sub']
    with storage.LOCK,auth.database() as db:
        row=db.execute("SELECT users.* FROM users JOIN oauth_identities ON users.id=oauth_identities.user_id WHERE provider='google' AND subject=?",(subject,)).fetchone()
        if target:
            current=auth.current_user()
            if not current or current['id']!=target:raise LoginError('expired')
            if current['email']!=email:raise LoginError('different_email')
            if row and row['id']!=target:raise LoginError('already_linked')
            previous=db.execute("SELECT subject FROM oauth_identities WHERE provider='google' AND user_id=?",(target,)).fetchone()
            if previous and previous['subject']!=subject:raise LoginError('already_linked')
            db.execute("INSERT OR IGNORE INTO oauth_identities VALUES ('google',?,?,?)",(subject,target,email))
            return current
        if row:
            db.execute("UPDATE oauth_identities SET email=? WHERE provider='google' AND subject=?",(email,subject))
            return dict(row)
        # Password accounts have unverified emails. Never auto-link by email.
        if db.execute('SELECT 1 FROM users WHERE email=?',(email,)).fetchone():raise LoginError('link_required')
    name=claims.get('name') or email.split('@')[0]
    return auth.create_user(email,str(name).strip()[:30] or 'You','',google_subject=subject)

def callback():
    pending=None
    try:
        if not enabled():raise LoginError('unavailable')
        pending=consume()
        google_error=request.args.get('error')
        if google_error:
            if google_error in {'server_error','temporarily_unavailable'}:
                raise LoginError('failed')
            raise LoginError('canceled')
        claims=verified_claims(pending)
        with storage.LOCK:user=resolve(claims,pending['target_user'])
        auth.establish(user)
        return redirect(pending['return_to'])
    except LoginError as error:
        if str(error)=='failed' and pending:ops_incidents.record('action_google')
        session['oauth_error']=str(error) if str(error) in MESSAGES else 'failed'
    except Exception as error:
        # Never log callback codes, tokens, upstream responses or client secrets.
        current_app.logger.warning('Google sign-in failed: %s',type(error).__name__)
        ops_incidents.record('action_google')
        session['oauth_error']='failed'
    return redirect('/#profile' if pending and pending['target_user'] else '/#login')

class CallbackLogFilter(logging.Filter):
    def filter(self,record):
        message=record.getMessage()
        if CALLBACK+'?' in message:
            record.msg=re.sub(re.escape(CALLBACK)+r'\?[^\s"]*',CALLBACK+'?[redacted]',message)
            record.args=()
        return True

def install_logging():
    for name in ('werkzeug','gunicorn.access'):
        logger=logging.getLogger(name)
        if not any(isinstance(value,CallbackLogFilter) for value in logger.filters):logger.addFilter(CallbackLogFilter())
