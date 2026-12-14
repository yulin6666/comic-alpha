"""Password-gated private beta. Signed visitor sessions are separate workspaces."""
from datetime import timedelta
import hashlib
import hmac
import os
import secrets
import time
import uuid
import json
from urllib.parse import urlsplit
from flask import abort, jsonify, redirect, render_template, request, session, g
from flask.sessions import SecureCookieSessionInterface
from werkzeug.middleware.proxy_fix import ProxyFix
import account
import episode_bundle
from bundle_upload import BundleUpload
import hosted_settings
import storage
import presentation
from story_details import STORIES
from tenancy import OWNER, VISITOR_ID, visitor, visitors
from paths import data_root


def _credential_stamp(key):
    return hmac.new(os.environ['PANELPLAY_SESSION_SECRET'].encode(),os.environ[key].encode(),hashlib.sha256).hexdigest()


def _authenticated(key):
    return hmac.compare_digest(session.get(key,''),_credential_stamp('PANELPLAY_ADMIN_PASSWORD' if key=='admin' else 'PANELPLAY_ACCESS_PASSWORD'))


def csrf_token():
    if 'csrf' not in session: session['csrf']=secrets.token_urlsafe(32)
    return session['csrf']


def check_csrf():
    supplied=request.headers.get('X-CSRF-Token') or request.form.get('csrf','')
    if not supplied or not hmac.compare_digest(supplied,session.get('csrf','')):
        abort(403,description='This page has expired. Refresh it and try again.')


def _login_allowed():
    # Persist a global/IP login budget across restarts; don't trust client X-Forwarded-For.
    path=data_root()/'access-attempts.json'
    with storage.LOCK:
        value=json.loads(path.read_text()) if path.exists() else {}
        key=hashlib.sha256((request.remote_addr or '').encode()).hexdigest()[:24]
        now=time.time()
        value={k:[t for t in times if now-t<300] for k,times in value.items()}
        value={k:times for k,times in value.items() if times}
        if len(value.get(key,[]))>=30 or sum(map(len,value.values()))>=100:return False
        value.setdefault(key,[]).append(now)
        storage.atomic_json(path,value)
        return True


class HostedSessions(SecureCookieSessionInterface):
    def should_set_cookie(self, app, session):
        # A background response must not extend a login or restore an old
        # admin cookie after logout, import, or signing in from another tab.
        if request.endpoint == 'admin_dashboard_fragment':
            return False
        return super().should_set_cookie(app, session)


def install(app):
    app.session_interface = HostedSessions()
    hosted_settings.validate()
    origin=hosted_settings.public_url()
    origins_by_host={urlsplit(v).netloc:v for v in hosted_settings.allowed_origins()}
    app.secret_key=os.environ['PANELPLAY_SESSION_SECRET']
    app.config.update(MAX_CONTENT_LENGTH=101*1024*1024,SESSION_COOKIE_NAME='panelplay_session',SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SECURE=origin.startswith('https://'),SESSION_COOKIE_SAMESITE='Lax',
                      PERMANENT_SESSION_LIFETIME=timedelta(days=30))
    # Trust the Railway TLS terminator's scheme only, never its Host or arbitrary client IPs.
    app.wsgi_app=ProxyFix(app.wsgi_app,x_for=0,x_proto=1,x_host=0)

    @app.before_request
    def hosted_guard():
        railway_health = (request.host == 'healthcheck.railway.app'
                          and request.path == '/api/health'
                          and request.method in {'GET', 'HEAD'})
        request_origin=origins_by_host.get(request.host)
        if request_origin is None and not railway_health:
            return jsonify(error='This hostname is not allowed.'),403
        if request.path=='/api/health':return None
        if request.path.startswith('/static/'):return None
        if request.headers.get('Origin') and request.headers['Origin']!=request_origin:
            return jsonify(error='This request origin is not allowed.'),403
        # Stripe authenticates this one POST route with its raw-body signature.
        # Visitor sessions and browser CSRF cannot authenticate provider callbacks.
        if request.path=='/api/payments/webhook' and request.method=='POST':
            if request.content_length and request.content_length>256*1024:abort(413)
            return None
        if request.path!='/admin/import' and request.content_length and request.content_length>26*1024*1024:
            abort(413)
        if request.path=='/access':return redirect('/#login')
        if request.path=='/admin/login':
            if request.method=='POST':check_csrf()
            return None
        if request.path.startswith('/admin'):
            if not _authenticated('admin'):
                if request.endpoint == 'admin_dashboard_fragment':
                    return '', 401
                if request.endpoint == 'admin_live':
                    return redirect('/admin/login?next=live')
                return redirect('/admin/login')
            if request.method not in {'GET','HEAD','OPTIONS'}:check_csrf()
        if request.path.startswith(('/api/scenarios','/api/revenge')) or request.path.endswith('/rewrite') or (request.path=='/api/productions' and request.method=='POST'):
            abort(404)

    @app.after_request
    def private_headers(response):
        if not request.path.startswith('/static/'):
            response.headers['Cache-Control']='no-store'
        response.headers['X-Frame-Options']='DENY'
        response.headers['Content-Security-Policy']="default-src 'self'; img-src 'self' blob: data:; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
        return response

    def login_page(admin=False):
        key='admin' if admin else 'access'
        message=None;status=200
        if request.method=='POST':
            if not _login_allowed():message='Too many attempts. Try again in 5 minutes.';status=429
            elif hmac.compare_digest(request.form.get('password','').encode(),os.environ['PANELPLAY_ADMIN_PASSWORD' if admin else 'PANELPLAY_ACCESS_PASSWORD'].encode()):
                session[key]=_credential_stamp('PANELPLAY_ADMIN_PASSWORD' if admin else 'PANELPLAY_ACCESS_PASSWORD')
                session.permanent=True
                session['csrf']=secrets.token_urlsafe(32)
                if not admin:session.setdefault('visitor',uuid.uuid4().hex)
                if admin and request.args.get('next') == 'live':
                    return redirect('/admin/live')
                return redirect('/admin' if admin else '/')
            else:message='Incorrect password. Please try again.';status=401
        return render_template('access.html',admin=admin,error=message,csrf=csrf_token()),status

    app.add_url_rule('/access','access',lambda:redirect('/#login'),methods=['GET','POST'])
    app.add_url_rule('/admin/login','admin_login',lambda:login_page(True),methods=['GET','POST'])

    @app.get('/admin/live')
    def admin_live():
        import admin_dashboard
        return render_template('admin_live.html', dashboard=admin_dashboard.overview())

    @app.route('/admin/users', methods=['GET', 'POST'])
    def admin_users():
        import admin_dashboard
        query = request.form.get('q', '').strip()
        page = request.form.get('page', 1, type=int)
        if len(query) > 254 or page < 1:
            abort(400)
        return render_template('admin_users.html', csrf=csrf_token(),
                               directory=admin_dashboard.directory(query, page))

    @app.get('/admin/users/<identity>')
    def admin_user_detail(identity):
        import admin_dashboard
        detail = admin_dashboard.account_detail(identity)
        if detail is None:
            abort(404)
        return render_template('admin_user_detail.html', user=detail)

    @app.get('/admin/dashboard')
    def admin_dashboard_fragment():
        import admin_dashboard
        if request.headers.get('X-Admin-Dashboard') != '1':
            abort(403)
        return render_template('admin_dashboard.html', dashboard=admin_dashboard.overview())

    @app.get('/admin')
    def admin_home():
        import admin_dashboard
        rows=[]
        for identity in visitors():
            with visitor(identity):
                # Viewing the dashboard must not initialize an absent ledger.
                value=account.public() if account.path().is_file() else {'name':'—','balance':'—'}
                rows.append({'id':identity,'name':value['name'],'balance':value['balance'],'works':admin_dashboard.work_count(identity)})
        import auth
        import featured
        import privacy_reports
        pins = featured.selections()
        published, missing = [], []
        for slug, story in STORIES.items():
            if slug in pins:
                published.append({'slug': slug, 'title': story['title']})
            else:
                missing.append(story['title'])
        return render_template('admin.html', csrf=csrf_token(), rows=rows, published=published,
                               dashboard=admin_dashboard.overview(rows),
                               deletion_requests=auth.pending_deletions(), privacy_reports=privacy_reports.pending(),
                               missing=missing, total=len(STORIES), imported=session.pop('admin_import', None),
                               request_id=uuid.uuid4().hex,welcome_credits=account.welcome_credits(),page_price=account.PRICE)

    # Same hosted admin authentication, origin and CSRF checks as the form.
    app.add_url_rule('/admin/import/chunk', 'admin_import_chunk', BundleUpload().receive, methods=['POST'])

    @app.post('/admin/import')
    def admin_import():
        upload=request.files.get('bundle')
        if not upload:raise ValueError('Choose the private story ZIP exported from your local workspace.')
        result = episode_bundle.import_bundle(upload.stream)
        session['admin_import'] = {
            'title': presentation.title(result['title']), 'pages': result['pageCount'],
            'listed': any(story['title'] == result['title'] for story in STORIES.values()),
        }
        return redirect('/admin')

    @app.post('/admin/privacy-reports/<identity>/resolve')
    def resolve_privacy_report(identity):
        import privacy_reports
        privacy_reports.resolve(identity)
        return redirect('/admin', code=303)

    @app.post('/admin/credits')
    def admin_credits():
        identity=request.form.get('visitor','')
        if identity not in visitors():raise ValueError('Visitor workspace not found.')
        try:amount=int(request.form.get('amount',''))
        except ValueError:raise ValueError('Enter a whole number of credits.') from None
        with visitor(identity):account.grant(amount,request.form.get('requestId',''))
        return redirect('/admin')

    @app.post('/admin/logout')
    def admin_logout():
        session.pop('admin_import', None)
        session.pop('admin',None)
        return redirect('/admin/login')
