"""Optional account recovery keys; only hashes are stored on the server."""
import hashlib
import hmac
import re
import secrets
from flask import session
import account
import auth
from tenancy import hosted,visitor
from paths import data_root
from storage import LOCK,atomic_json


def create():
    user=auth.current_user()
    if not user:raise ValueError('Sign in to save a recovery key.')
    key=user['id']+'.'+secrets.token_urlsafe(32)
    with LOCK:
        value=account.get();value['recoveryHash']=hashlib.sha256(key.encode()).hexdigest()
        atomic_json(account.path(),value)
    return {'recoveryKey':key}


def verified(body):
    auth.allow_attempt()
    key=body.get('recoveryKey','') if isinstance(body,dict) else ''
    if not isinstance(key,str) or not re.fullmatch(r'[a-f0-9]{32}\.[A-Za-z0-9_-]{43}',key):
        raise ValueError('Invalid recovery key.')
    identity=key.split('.')[0]
    user=auth.find_user(identity) or auth.find_user(workspace=identity)
    workspace=user['workspace'] if user else identity
    root=data_root() if workspace=='local' and not hosted() else data_root()/'visitors'/workspace
    if not (root/'player-account.json').is_file():raise ValueError('Invalid recovery key.')
    with LOCK,visitor(workspace):
        value=account.get()
        if not hmac.compare_digest(value.get('recoveryHash',''),hashlib.sha256(key.encode()).hexdigest()):
            raise ValueError('Invalid recovery key.')
    return user,workspace


def restore(body):
    user,workspace=verified(body)
    if user:
        auth.establish(user)
        return auth.status() | {'restored':True}
    session.clear();session['visitor']=workspace;auth.csrf_token()
    return {'restored':True,'needsAccount':True}


def recover_account(body):
    new_password=auth.password(body.get('newPassword') if isinstance(body,dict) else None)
    user,workspace=verified(body)
    if not user:
        session.clear();session['visitor']=workspace;auth.csrf_token()
        return {'needsAccount':True}
    auth.set_password(user,new_password)
    with LOCK,visitor(workspace):
        value=account.get();value.pop('recoveryHash',None);atomic_json(account.path(),value)
    auth.establish(auth.find_user(user['id']))
    return auth.status()
