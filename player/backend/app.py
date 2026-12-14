import io
import json
import mimetypes
import os
from pathlib import Path
import shutil
import zipfile
from urllib.parse import urlsplit
from flask import Flask, Request, g, jsonify, redirect, request, send_file
from werkzeug.exceptions import HTTPException
from hosted_settings import image_settings
import auth
import google_login
import storage
import saved_photos
import generation
import scenarios
import reading
import account
import featured
import opening_lettering
import opening_redraw
import presentation
import naming
import payments
import ops_incidents
import recovery
import search_discovery
import search_pages
import stripe
from tenancy import hosted
from hosted_settings import image_settings


class PhotoRequest(Request):
    def _private_photo_upload(self):
        return hosted() and self.method=='POST' and self.path.startswith('/api/') and (self.path=='/api/photos' or self.path.endswith(('/cast','/generate')))

    @property
    def max_content_length(self):
        if hosted() and self.path in {'/api/privacy/report','/api/feedback'}:return 8192
        if hosted() and self.path == '/api/photos':return 13*1024*1024
        return 26*1024*1024 if self._private_photo_upload() else super().max_content_length

    @property
    def max_form_parts(self):
        return 12 if self._private_photo_upload() else super().max_form_parts

    def _get_file_stream(self, total_content_length, content_type, filename=None, content_length=None):
        if self._private_photo_upload():
            # Werkzeug otherwise spills larger multipart uploads to disk.
            return io.BytesIO()
        return super()._get_file_stream(total_content_length, content_type, filename, content_length)


def create_app():
    # Slim containers may not ship /etc/mime.types. Keep nosniff enabled.
    mimetypes.add_type('image/webp', '.webp')
    app=Flask(__name__,static_folder=str(Path(__file__).resolve().parents[1]/'static'),static_url_path='/static')
    app.request_class = PhotoRequest
    google_login.install_logging()
    app.config['MAX_CONTENT_LENGTH']=26*1024*1024
    app.config['EXPOSE_STORYBOARD_LIBRARY']=False
    if hosted():
        import hosting
        hosting.install(app)

    @app.before_request
    def local_only():
        if hosted():
            return None
        if request.remote_addr not in {'127.0.0.1','::1'}:
            return jsonify(error='This mode is available on this computer only.'),403
        if urlsplit('http://' + request.host).hostname not in {'localhost','127.0.0.1','::1'}:
            return jsonify(error='Local mode only accepts localhost addresses.'),403
        origin=request.headers.get('Origin')
        if origin:
            parsed=urlsplit(origin)
            if parsed.scheme not in {'http','https'} or parsed.netloc!=request.host:
                return jsonify(error='This request origin is not allowed.'),403

    auth.install(app)
    import feedback
    feedback.install(app)

    @app.after_request
    def headers(response):
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='same-origin'
        if request.path.startswith('/api/'):
            response.headers['Cache-Control']='no-store'
        if ((request.path.startswith(('/api/','/auth/','/admin')) and not search_discovery.is_opening_media())
                or request.path in {'/access','/login','/register','/static/index.html'}):
            response.headers['X-Robots-Tag']='noindex'
        if not hosted() and not request.path.startswith('/static/'):
            response.headers['X-Robots-Tag']='noindex'
        if (response.status_code >= 500 and not getattr(g, 'expected_payment_decline', False)
                and request.endpoint not in {'operator_summary', 'health'}):
            kind = {
                'send_email_code':'action_email', 'google_start':'action_google',
                'create_checkout':'action_stripe', 'sync_payment_order':'action_stripe',
                'stripe_webhook':'action_stripe',
            }.get(request.endpoint, 'request_5xx')
            ops_incidents.record(kind)
        return response

    @app.errorhandler(Exception)
    def error_response(error):
        if isinstance(error,stripe.StripeError):
            # Ordinary issuer declines are not an outage. Do not log upstream
            # error bodies, parameter names, card details or order identifiers.
            g.expected_payment_decline = isinstance(error, stripe.CardError)
            app.logger.error('Stripe request failed: %s',type(error).__name__)
            return jsonify(error='Unable to confirm with Stripe. Please retry; keep the same checkout attempt.'),503
        if isinstance(error,HTTPException):
            if error.code == 413 and request.path == '/admin/import/chunk':
                return jsonify(error='Each upload chunk must be 1 MiB or smaller.'), 413
            if error.code == 413 and request.path == '/admin/import':
                return jsonify(error='Story bundles must be 100 MB or smaller.'), 413
            return jsonify(error='Upload too large. Each photo must be 12 MB or smaller.' if error.code==413 else error.description),error.code
        if isinstance(error,FileNotFoundError):
            return jsonify(error=presentation.job_error(str(error))),404
        if isinstance(error,(ValueError,TypeError,KeyError)):
            return jsonify(error=presentation.job_error(str(error))),400
        app.logger.error('Request failed: %s',type(error).__name__)
        return jsonify(error='Something went wrong. Please try again.'),500

    @app.get('/')
    def home():
        return search_pages.render_home() if hosted() else app.send_static_file('index.html')

    @app.get('/stories', strict_slashes=False)
    def search_catalog():
        return redirect('/#stories',code=308)

    @app.get('/stories/<path:slug>')
    def search_story(slug):
        if slug.endswith('/') and slug[:-1] in featured.STORIES:
            return redirect('/stories/'+slug[:-1],code=308)
        return search_pages.render_story(slug)

    @app.get('/how-it-works')
    def search_guide():
        return search_discovery.guide()

    @app.get(search_discovery.EXAMPLES)
    def search_examples():
        return search_pages.render_examples()

    @app.get(search_discovery.PHOTOS)
    def search_photos():
        return search_pages.render_photo_guide()

    @app.get('/<string:token>.txt')
    def search_indexnow(token):
        return search_discovery.indexnow_key(token + '.txt')

    @app.get('/robots.txt')
    def search_robots():
        return search_discovery.robots()

    @app.get('/sitemap.xml')
    def search_sitemap():
        return search_discovery.sitemap()

    @app.post('/api/privacy/report')
    def privacy_report():
        if not hosted():return jsonify(error='Reports are available on the hosted site.'),404
        import privacy_reports
        return jsonify(privacy_reports.submit(request.get_json(silent=True))),201

    @app.get('/api/health')
    def health():
        return jsonify(status='ok',app='PanelPlay Player')

    @app.get('/api/ops/summary')
    def operator_summary():
        from ops_summary import summary
        return jsonify(summary())

    @app.get('/api/config')
    def config():
        return jsonify(auth.status() | {'hosted':hosted(),'generationReady':bool(image_settings()['apiKey'])} | google_login.public_config())

    @app.post('/api/auth/google/start')
    def google_start():return jsonify(google_login.start(request.get_json(silent=True)))

    @app.get('/auth/google/callback')
    def google_callback():return google_login.callback()

    @app.get('/api/auth/me')
    def auth_me():return jsonify(auth.status())

    @app.post('/api/auth/register')
    def auth_register():return jsonify(auth.register(request.get_json(silent=True))),201

    @app.post('/api/auth/login')
    def auth_login():return jsonify(auth.login(request.get_json(silent=True)))

    @app.post('/api/auth/logout')
    def auth_logout():return jsonify(auth.logout())

    @app.post('/api/auth/password')
    def auth_password():return jsonify(auth.change_password(request.get_json(silent=True)))

    @app.post('/api/auth/recover')
    def auth_recover():return jsonify(recovery.recover_account(request.get_json(silent=True)))

    @app.get('/api/storyboards')
    def storyboards():
        if not app.config['EXPOSE_STORYBOARD_LIBRARY']:
            return jsonify(error='Page not found.'),404
        return jsonify(items=storage.listing('storyboards'))

    @app.get('/api/catalog')
    def catalog():
        return jsonify(featured.public_catalog())

    @app.get('/api/episode')
    def episode():
        return jsonify(featured.public_episode())

    def public_opening_image(identity,story_id=None):
        result=featured.image(identity,story_id,lettered=True)
        if isinstance(result,opening_redraw.Redraw):
            response=send_file(io.BytesIO(result.data),mimetype='image/webp',conditional=False,
                               download_name='opening.webp')
            response.headers['X-Opening-Art']='approved-ai-redraw'
            return response
        if isinstance(result,bytes):
            encoded=request.accept_encodings['gzip']>0
            if encoded:result=opening_lettering.compressed(result)
            response=send_file(io.BytesIO(result),mimetype='image/svg+xml',conditional=False,
                               download_name='opening.svg')
            response.vary.add('Accept-Encoding')
            if encoded:response.headers['Content-Encoding']='gzip'
            return response
        return send_file(result,conditional=True)

    @app.get('/api/episode/pages/<identity>/image')
    def episode_image(identity):
        return public_opening_image(identity)

    @app.post('/api/episode/cast')
    def episode_cast():
        return jsonify(storage.public_manifest(featured.cast(request.form,request.files))),201

    @app.get('/api/stories/<story_id>')
    def story_opening(story_id):
        return jsonify(featured.public_episode(story_id))

    @app.get('/api/stories/<story_id>/cover')
    def story_cover(story_id):
        episode=featured.public_episode(story_id)
        return send_file(featured.image(episode['startPageId'],story_id),conditional=True)

    @app.get('/api/stories/<story_id>/pages/<identity>/image')
    def story_opening_image(story_id,identity):
        return public_opening_image(identity,story_id)

    @app.post('/api/stories/<story_id>/cast')
    def story_cast(story_id):
        return jsonify(storage.public_manifest(featured.cast(request.form,request.files,story_id))),201

    @app.get('/api/scenarios')
    def scenario_list():
        return jsonify(items=scenarios.CATALOG)

    @app.get('/api/scenarios/<identity>')
    def scenario_preview(identity):
        book=scenarios.build(identity)
        if identity=='boss':book['originalUrls']={'0':'/static/assets/boss-demo-page.png'}
        return jsonify(book)

    @app.get('/api/account')
    def get_account():
        return jsonify(account.public() | {'deletionRequest': auth.deletion_status()})

    @app.route('/api/account/deletion-request', methods=['POST', 'DELETE'])
    def account_deletion_request():
        withdraw = request.method == 'DELETE'
        return jsonify(auth.change_deletion_request(request.get_json(silent=True), withdraw=withdraw)), 200 if withdraw else 202

    @app.get('/api/payments/config')
    def payment_config():return jsonify(payments.catalog())

    @app.post('/api/payments/checkout')
    def create_checkout():return jsonify(payments.checkout(request.get_json(silent=True)))

    @app.get('/api/payments/orders/<identity>')
    def payment_order(identity):return jsonify(payments.get_order(identity))

    @app.post('/api/payments/orders/<identity>/sync')
    def sync_payment_order(identity):return jsonify(payments.sync(identity))

    @app.post('/api/payments/webhook')
    def stripe_webhook():
        return jsonify(payments.webhook(request.get_data(cache=False),request.headers.get('Stripe-Signature','')))

    @app.post('/api/account/recovery-key')
    def recovery_key():return jsonify(recovery.create())

    @app.post('/api/account/restore')
    def restore_workspace():return jsonify(recovery.restore(request.get_json(silent=True)))

    @app.patch('/api/account')
    def set_account():
        return jsonify(account.profile(request.get_json(silent=True) or {}))

    @app.post('/api/account/claim')
    def claim():
        return jsonify(account.claim(request.get_json(silent=True) or {}))

    @app.patch('/api/account/preferences')
    def preferences():
        return jsonify(account.preferences(request.get_json(silent=True) or {}))

    @app.post('/api/revenge')
    def revenge():
        self_name=request.form.get('selfName','').strip()
        other_name=request.form.get('opponentName','').strip()
        premise=request.form.get('premise','').strip()
        if not 1<=len(self_name)<=100 or not 1<=len(other_name)<=100 or len(premise)>500:
            raise ValueError('Enter both character names. Keep the opening note under 500 characters.')
        scenario=request.form.get('scenario','')
        source=scenarios.build(scenario,self_name,other_name,premise)
        work=storage.create_production('',request.form.get('title','').strip(),self_name,other_name,
             request.files.get('selfPhoto'),request.files.get('opponentPhoto'),source=source,scenario=scenario)
        return jsonify(storage.public_manifest(work)),201

    @app.get('/api/storyboards/<identity>')
    def storyboard(identity):
        if not app.config['EXPOSE_STORYBOARD_LIBRARY']:
            return jsonify(error='Page not found.'),404
        book=storage.load('storyboards',identity)
        book['originalUrls']={key:storage.file_url('storyboards',identity,value) for key,value in book.get('originals',{}).items()}
        return jsonify(book)

    @app.get('/api/<kind>/<identity>/files/<filename>')
    def file(kind,identity,filename):
        if kind not in {'storyboards','productions'} or (kind=='storyboards' and not app.config['EXPOSE_STORYBOARD_LIBRARY']):
            return jsonify(error='File not found.'),404
        return send_file(storage.safe_file(kind,identity,filename),conditional=True)

    @app.get('/api/productions')
    def productions():
        return jsonify(items=storage.listing('productions'))

    @app.post('/api/productions')
    def create():
        manifest=storage.create_production(request.form.get('storyboardId',''),request.form.get('title','').strip(),
                     request.form.get('maleName','').strip(),request.form.get('femaleName','').strip(),
                     request.files.get('malePhoto'),request.files.get('femalePhoto'))
        return jsonify(storage.public_manifest(manifest)),201

    @app.get('/api/photos')
    def list_saved_photos():
        if not hosted():return jsonify(error='Photo storage is available on the hosted site.'),404
        return jsonify(items=saved_photos.entries(),limit=saved_photos.LIMIT)

    @app.post('/api/photos')
    def save_account_photo():
        if not hosted():return jsonify(error='Photo storage is available on the hosted site.'),404
        if request.form.getlist('storageConsent') != [saved_photos.SAVE_CONSENT] or request.form.getlist('photoConsent') != ['v1']:
            raise ValueError('Separately confirm permission to use and save this photo.')
        if set(request.files) != {'photo'} or len(request.files.getlist('photo')) != 1:
            raise ValueError('Select exactly one photo to save.')
        return jsonify(photo=saved_photos.save(request.files['photo'])),201

    @app.get('/api/photos/<identity>/image')
    def get_account_photo(identity):
        if not hosted():return jsonify(error='Photo storage is available on the hosted site.'),404
        # The account guard, plus the authenticated account ID in the path
        # resolution, applies equally to images and to generation by ID.
        with storage.LOCK:
            response=send_file(io.BytesIO(saved_photos.path_for(identity).read_bytes()),
                               mimetype='image/jpeg',conditional=False)
        response.headers['Cross-Origin-Resource-Policy']='same-origin'
        return response

    @app.delete('/api/photos/<identity>')
    def delete_account_photo(identity):
        if not hosted():return jsonify(error='Photo storage is available on the hosted site.'),404
        saved_photos.remove(identity)
        return jsonify(deleted=True)

    @app.get('/api/productions/<identity>')
    def production(identity):
        with storage.LOCK:
            return jsonify(storage.public_manifest(storage.load('productions',identity)))

    @app.patch('/api/productions/<identity>/characters')
    def rename_characters(identity):
        body=request.get_json(silent=True)
        if not isinstance(body,dict):raise ValueError('Provide both character names.')
        with storage.LOCK:
            manifest=storage.load('productions',identity)
            if manifest['status'] in {'queued','generating','writing'}:
                raise ValueError('Wait for generation to finish before changing character names.')
            if naming.set_names(manifest,body.get('maleName'),body.get('femaleName')):
                generation.save(manifest)
            return jsonify(storage.public_manifest(manifest))

    @app.put('/api/productions/<identity>/reading')
    def reading_position(identity):
        return jsonify(storage.public_manifest(reading.update(identity,request.get_json(silent=True) or {})))

    @app.post('/api/productions/<identity>/rewrite')
    def rewrite(identity):
        return jsonify(storage.public_manifest(scenarios.rewrite(identity))),202

    @app.post('/api/productions/<identity>/generate')
    def generate(identity):
        if hosted():
            if request.mimetype!='multipart/form-data' or request.form.get('photoConsent')!='v1':
                raise ValueError('Confirm your age and permission, then choose both photos.')
            try:body={'pages':json.loads(request.form.get('pages','null'))}
            except (ValueError,TypeError):raise ValueError('Choose valid pages to generate.') from None
            return jsonify(storage.public_manifest(generation.start(identity,body,request.files,request.form))),202
        body=request.get_json(silent=True)
        if not isinstance(body,dict):
            raise ValueError('Provide valid generation settings.')
        return jsonify(storage.public_manifest(generation.start(identity,body))),202

    @app.patch('/api/productions/<identity>/pages/<int:index>')
    def select_version(identity,index):
        with storage.LOCK:
            manifest=storage.load('productions',identity)
            if manifest['status'] in {'queued','generating','writing'}:
                raise ValueError('Wait for generation to finish before switching versions.')
            body=request.get_json(silent=True) or {}
            value=body.get('version')
            page=manifest['pages'].get(str(index),{})
            if type(value) is not int or not 0<=value<len(page.get('versions',[])):
                raise ValueError('Image version not found.')
            page['current']=value
            generation.save(manifest)
        return jsonify(storage.public_manifest(manifest))

    @app.get('/api/productions/<identity>/download')
    def download(identity):
        with storage.LOCK:
            manifest=storage.load('productions',identity)
            scope=request.args.get('scope','all')
            if scope not in {'all','route'}:raise ValueError('Choose this path or all drawn branches to export.')
            indices=reading.validate_route(manifest['source'],manifest.get('reading',{}).get('route',[])) if scope=='route' else sorted(int(i) for i,p in manifest['pages'].items() if p.get('versions'))
            if scope=='route' and any(not manifest['pages'].get(str(i),{}).get('versions') for i in indices):
                raise ValueError('Some pages on this path have not been drawn. Generate them before downloading.')
            if not any(p.get('versions') for p in manifest['pages'].values()):
                raise ValueError('No comic images have been generated yet.')
            output=io.BytesIO()
            with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as archive:
                # Export only selected outputs and the storyboard; uploaded photos stay private.
                exported=storage.reader_source(manifest['source'])
                if scope=='route':
                    exported['pages']=[exported['pages'][i] for i in indices]
                    exported.pop('interaction',None)
                    exported['exportedRoute']=manifest['reading']['route']
                archive.writestr('storyboard.json',json.dumps(exported,ensure_ascii=False,indent=2))
                for order,index in enumerate(indices):
                    page=manifest['pages'][str(index)]
                    version=page['versions'][page['current']]
                    number=order+1 if scope=='route' else index+1
                    archive.write(storage.safe_file('productions',identity,version['file']),f'page-{number:02}.png')
            output.seek(0)
        suffix='-this-path' if scope=='route' else '-all-drawn-branches'
        return send_file(output,mimetype='application/zip',as_attachment=True,download_name=presentation.title(manifest['title'])+suffix+'.zip')

    @app.delete('/api/productions/<identity>')
    def delete(identity):
        with storage.LOCK:
            manifest=storage.load('productions',identity)
            if manifest['status'] in {'queued','generating','writing'}:
                raise ValueError('Wait for generation to finish before deleting this comic.')
            shutil.rmtree(storage.folder('productions',identity))
        return jsonify(ok=True)

    return app


app=create_app()
if __name__=='__main__':
    generation.recover_jobs()
    app.run(host='127.0.0.1',port=int(os.getenv('PLAYER_PORT',8101)),threaded=True,debug=False)
