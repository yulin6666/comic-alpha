"""Cloud HTTP boundary: OIDC, sessions, CSRF, quotas and private tenant views."""
import hashlib
import hmac
import io
import json
import logging
import re
import secrets
from contextlib import ExitStack
from flask import (g, request, jsonify, redirect, send_file, abort, session)
from sqlalchemy import select, insert, delete
from cloud.db import Database, users, workspaces, workspace_summary, sessions, assets, jobs, timestamp
from cloud.settings import Settings
from cloud.storage import ObjectStore
from cloud.workspace import current, open_view, WorkspaceConflict
from cloud.jobs import AI_PATHS, enqueue, cancel, public_job, units_for, JobError

logger = logging.getLogger(__name__)
PUBLIC_PATHS = {"/api/health", "/api/readyz", "/login", "/auth/login", "/auth/callback"}
IMAGE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.(?:png|jpe?g|webp|gif)$", re.I)
ALLOWED_STYLES = {"american", "watercolor", "shonen", "reference"}


def issue_session(db, user_id):
    token, csrf = secrets.token_urlsafe(32), secrets.token_hex(32)
    digest = hashlib.sha256(token.encode()).hexdigest()
    with db.engine.begin() as connection:
        connection.execute(insert(sessions).values(token_hash=digest, user_id=user_id, csrf=csrf,
                                                   expires_at=timestamp() + 7 * 86400))
    return token, csrf


def sanitize_body(data):
    if not isinstance(data, dict):
        raise JobError("请求需要 JSON 对象。")
    # These values are selected by the platform, never by a public browser.
    data = {k: v for k, v in data.items() if k not in {
        "api_key", "google_api_key", "base_url", "text_provider", "model_provider", "image_provider",
        "model", "image_model", "image_quality", "image_size",
    }}
    for name in ("comic_style", "style"):
        if name in data and data[name] not in ALLOWED_STYLES:
            raise JobError("请选择公开服务支持的漫画风格。")
    for name in ("page_count", "chapter_count", "pageCount", "chapterCount"):
        if name in data and (type(data[name]) is not int or not 1 <= data[name] <= 5):
            raise JobError("单次生成数量必须在 1–5 之间。")
    for name in ("prompt", "instruction", "idea", "custom_requirements"):
        if isinstance(data.get(name), str) and len(data[name]) > 30000:
            raise JobError("输入内容过长，请控制在 30000 字符以内。")
    for name in ("reference_img", "reference_imgs", "extra_body"):
        values = data.get(name)
        if values is None:
            continue
        values = values if isinstance(values, list) else [values]
        if len(values) > 6:
            raise JobError("每次最多使用 6 张参考图。")
        for item in values:
            value = item.get("imageUrl") if isinstance(item, dict) else item
            if not isinstance(value, str) or not (
                re.fullmatch(r"/(?:backend/)?static/images/[A-Za-z0-9][A-Za-z0-9._-]*\.(?:png|jpe?g|webp|gif)", value, re.I)
                or value.startswith(("data:image/png;base64,", "data:image/jpeg;base64,", "data:image/webp;base64,"))
            ):
                raise JobError("参考图必须是当前空间的图片或上传的图片内容。")
            if value.startswith("data:image/"):
                import base64
                from PIL import Image
                try:
                    content = base64.b64decode(value.split(",", 1)[1], validate=True)
                    with Image.open(io.BytesIO(content)) as image:
                        if image.format not in {"PNG", "JPEG", "WEBP"} or image.width * image.height > 12_000_000:
                            raise ValueError("unsupported image dimensions")
                        image.verify()
                except Exception:
                    raise JobError("参考图无效，或超过 1200 万像素，请缩小后上传。") from None
    return data


def provider_body(data, settings):
    return {**data, "api_key": settings.openai_key, "google_api_key": settings.google_key,
        "base_url": settings.openai_base_url, "text_provider": settings.text_provider,
        "model_provider": settings.text_provider, "model": settings.text_model,
        "image_provider": settings.image_provider, "image_model": settings.image_model,
        "image_quality": "medium", "image_size": "1024x1536"}


def private_image(app, filename=None, asset_id=None):
    cloud = app.extensions["cloud"]
    with cloud["db"].engine.connect() as connection:
        query = select(assets).where(assets.c.workspace_id == g.cloud_workspace["id"])
        if filename is not None:
            if not IMAGE_NAME.fullmatch(filename):
                abort(404)
            query = query.where(assets.c.path == "images/" + filename)
        else:
            query = query.where(assets.c.id == asset_id)
        row = connection.execute(query).mappings().first()
    if not row:
        abort(404)
    content = cloud["store"].get(row["object_key"], 20 * 1024 * 1024)
    response = send_file(io.BytesIO(content), mimetype=row["content_type"], download_name=row["path"].rsplit("/", 1)[-1],
                         max_age=0)
    response.headers["Cache-Control"] = "private, no-store"
    return response


def install(app, settings=None, store=None):
    settings = settings or Settings.from_env()
    settings.validate()
    db = Database(settings.database_url)
    db.settings = settings
    app.extensions["cloud"] = {"settings": settings, "db": db, "store": store or ObjectStore(settings)}
    app.config.update(SECRET_KEY=settings.secret_key, MAX_CONTENT_LENGTH=8 * 1024 * 1024,
        SESSION_COOKIE_NAME="comic_oauth", SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=not settings.testing, SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=600)
    from authlib.integrations.flask_client import OAuth
    oauth = OAuth(app)
    oauth.register("identity", client_id=settings.oidc_client_id, client_secret=settings.oidc_client_secret,
        server_metadata_url=settings.oidc_issuer.rstrip("/") + "/.well-known/openid-configuration",
        client_kwargs={"scope": "openid profile email", "code_challenge_method": "S256"})
    app.extensions["cloud"]["oauth"] = oauth

    @app.before_request
    def cloud_boundary():
        # Only an application-created WSGI environment can assert this marker.
        # No header, IP address or query parameter is accepted as internal auth.
        view = current.get()
        if request.environ.get("comic.cloud_job") is True and view:
            g.cloud_workspace = view.row
            g.cloud_user = {"id": view.owner_id}
            request.environ["comic.cloud_authorized"] = True
            request._cached_json = (provider_body(request.get_json(), settings),) * 2
            return None
        if request.path in PUBLIC_PATHS or is_public_asset(request.path):
            return None
        token = request.cookies.get("comic_session", "")
        with db.engine.connect() as connection:
            identity = connection.execute(select(sessions, users.c.name).join(users, users.c.id == sessions.c.user_id).where(
                sessions.c.token_hash == hashlib.sha256(token.encode()).hexdigest(), sessions.c.expires_at > timestamp())).mappings().first() if token else None
            workspace = connection.execute(select(*workspace_summary).where(workspaces.c.owner_id == identity["user_id"])).mappings().first() if identity else None
        if not identity or not workspace:
            return (jsonify(error="请先登录。", code="authentication_required"), 401) if request.path.startswith(("/api/", "/static/", "/backend/")) else redirect("/login")
        g.cloud_user = {"id": identity["user_id"], "name": identity["name"]}
        g.cloud_workspace = dict(workspace)
        g.cloud_csrf = identity["csrf"]
        request.environ["comic.cloud_authorized"] = True
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("Origin")
            if origin and origin != settings.public_url:
                return jsonify(error="不允许来自其他站点的写入请求。"), 403
            if not hmac.compare_digest(request.headers.get("X-CSRF-Token", ""), identity["csrf"]):
                return jsonify(error="登录验证已过期，请刷新页面。", code="csrf_required"), 403
        if request.path.startswith("/api/") and not db.rate_limit("user:" + identity["user_id"], 120):
            return jsonify(error="请求过于频繁，请稍后再试。"), 429
        if request.path == "/api/proxy-image":
            return jsonify(error="公网服务不支持任意地址图片代理。"), 410
        if request.path in AI_PATHS and request.method == "POST":
            if not db.rate_limit("generation:" + identity["user_id"], 10):
                return jsonify(error="生成请求过于频繁，请稍后再试。"), 429
            try:
                body = sanitize_body(request.get_json(silent=True))
                if not settings.generation_enabled and units_for(request.path, body):
                    return jsonify(error="生成服务正在维护，请稍后再试。"), 503
                job = enqueue(db, identity["user_id"], workspace["id"], request.path, body,
                              request.headers.get("Idempotency-Key", ""))
                return jsonify(job_id=job["id"], status=job["status"]), 202
            except JobError as error:
                return jsonify(error=str(error)), error.status
        # CRUD operations get a disposable, tenant-scoped view. No executable
        # code or personal local workspace is ever loaded from their snapshot.
        if request.path.startswith(("/api/console/", "/api/comicbrain/")):
            if request.method not in {"GET", "HEAD"} and workspace["active_job"]:
                return jsonify(error="生成期间空间暂时只读，请等待任务完成。", code="workspace_busy"), 409
            if request.method == "PUT" and request.path.startswith("/api/console/drafts/"):
                body = request.get_json(silent=True)
                draft = body.get("draft") if isinstance(body, dict) else None
                if isinstance(draft, dict):
                    try:
                        sanitize_body({k: draft[k] for k in ("pageCount", "chapterCount", "style") if k in draft})
                    except JobError as error:
                        return jsonify(error=str(error)), error.status
            stack = g.cloud_stack = ExitStack()
            g.cloud_view = stack.enter_context(open_view(db, app.extensions["cloud"]["store"],
                                                        workspace["id"], identity["user_id"]))
        return None

    @app.after_request
    def secure_response(response):
        view = getattr(g, "cloud_view", None)
        if view and request.method not in {"GET", "HEAD", "OPTIONS"} and 200 <= response.status_code < 300:
            try:
                with db.engine.begin() as connection:
                    view.save(connection)
            except WorkspaceConflict as error:
                response = jsonify(error=str(error), code="workspace_conflict")
                response.status_code = 409
            except Exception as error:
                logger.warning("Workspace persistence failed: type=%s", type(error).__name__)
                response = jsonify(error="保存未完成，请保留当前内容并重试。")
                response.status_code = 503
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; "
            "object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'")
        if not settings.testing:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if not is_public_asset(request.path):
            response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.teardown_request
    def cleanup(error):
        stack = getattr(g, "cloud_stack", None)
        if stack:
            stack.close()

    @app.errorhandler(413)
    def too_large(error):
        return jsonify(error="请求不能超过 8 MB。"), 413

    @app.errorhandler(Exception)
    def safe_error(error):
        from werkzeug.exceptions import HTTPException
        if isinstance(error, HTTPException):
            return jsonify(error=error.name), error.code
        logger.warning("Cloud request failed: path=%s type=%s", request.path, type(error).__name__)
        return jsonify(error="服务暂时不可用，请稍后重试。"), 503

    @app.get("/")
    def cloud_index():
        from runtime_paths import resource_root
        return send_file(resource_root() / "index.html")

    @app.get("/frontend/<path:filename>")
    def cloud_frontend(filename):
        return public_file("frontend/" + filename)

    @app.get("/assets/<path:filename>")
    def cloud_assets(filename):
        return public_file("assets/" + filename)

    @app.get("/login")
    def login_page():
        from runtime_paths import resource_root
        return send_file(resource_root() / "frontend/cloud-login.html")

    @app.get("/auth/login")
    def login():
        if not db.rate_limit("login:" + (request.remote_addr or "unknown"), 30):
            return "登录请求过于频繁，请稍后重试。", 429
        session.clear()
        session.permanent = True
        return oauth.identity.authorize_redirect(settings.public_url + "/auth/callback", nonce=secrets.token_urlsafe(32))

    @app.get("/auth/callback")
    def callback():
        try:
            token = oauth.identity.authorize_access_token()
            profile = token.get("userinfo")
            if not token.get("id_token") or not profile or profile.get("iss") != settings.oidc_issuer or not profile.get("sub"):
                raise ValueError("Invalid identity")
            user = db.identity(profile["iss"], profile["sub"], profile.get("name") or "创作者", settings)
            session.clear()
            value, csrf = issue_session(db, user["id"])
            response = redirect("/")
            response.set_cookie("comic_session", value, max_age=7 * 86400, secure=not settings.testing,
                                httponly=True, samesite="Lax", path="/")
            return response
        except PermissionError:
            return redirect("/login?error=registration_closed")
        except Exception as error:
            logger.warning("OIDC login failed: type=%s", type(error).__name__)
            session.clear()
            return redirect("/login?error=login_failed")

    @app.post("/auth/logout")
    def logout():
        digest = hashlib.sha256(request.cookies.get("comic_session", "").encode()).hexdigest()
        with db.engine.begin() as connection:
            connection.execute(delete(sessions).where(sessions.c.token_hash == digest))
        session.clear()
        response = jsonify(ok=True)
        response.delete_cookie("comic_session", path="/", secure=not settings.testing, httponly=True, samesite="Lax")
        return response

    @app.get("/runtime-config.js")
    def runtime_config():
        body = {"mode": "cloud", "apiBaseUrl": "/api", "workspaceId": g.cloud_workspace["id"],
                "workspace": {"name": g.cloud_workspace["name"]},
                "user": g.cloud_user, "csrfToken": g.cloud_csrf,
                "textProvider": settings.text_provider, "textModel": settings.text_model,
                "imageProvider": settings.image_provider, "imageModel": settings.image_model}
        return app.response_class("window.COMIC_RUNTIME = Object.freeze(" + json.dumps(body).replace("<", "\\u003c") + ");",
                                  mimetype="application/javascript")

    @app.get("/api/me")
    def me():
        return jsonify(user=g.cloud_user, workspace={"id": g.cloud_workspace["id"],
                       "name": g.cloud_workspace["name"]}, credits=g.cloud_workspace["credits"])

    @app.get("/api/jobs")
    def list_jobs():
        with db.engine.connect() as connection:
            fields = [jobs.c[name] for name in ("id", "path", "status", "units", "created_at", "started_at",
                                               "finished_at", "http_status")]
            result = connection.execute(select(*fields).where(jobs.c.workspace_id == g.cloud_workspace["id"],
                jobs.c.user_id == g.cloud_user["id"]).order_by(jobs.c.created_at.desc()).limit(30)).mappings()
            return jsonify(jobs=[{**dict(row), "has_result": row["status"] in {
                "succeeded", "failed", "uncertain", "cancelled"}} for row in result])

    @app.get("/api/jobs/<job_id>")
    def get_job(job_id):
        with db.engine.connect() as connection:
            row = connection.execute(select(jobs).where(jobs.c.id == job_id,
                jobs.c.workspace_id == g.cloud_workspace["id"], jobs.c.user_id == g.cloud_user["id"])).mappings().first()
        if not row:
            abort(404)
        return jsonify(public_job(dict(row)))

    @app.post("/api/jobs/<job_id>/cancel")
    def cancel_job(job_id):
        try:
            cancel(db, g.cloud_user["id"], g.cloud_workspace["id"], job_id)
            return jsonify(ok=True)
        except JobError as error:
            return jsonify(error=str(error)), error.status

    @app.get("/api/assets/<asset_id>")
    def get_asset(asset_id):
        return private_image(app, asset_id=asset_id)

    @app.get("/backend/static/images/<filename>")
    def legacy_image(filename):
        return private_image(app, filename=filename)

    @app.get("/api/workspace/export")
    def export_workspace():
        import zipfile
        cloud = app.extensions["cloud"]
        if not db.rate_limit("export:" + g.cloud_user["id"], 3, window=3600):
            return jsonify(error="导出过于频繁，请稍后再试。"), 429
        with open_view(db, cloud["store"], g.cloud_workspace["id"], g.cloud_user["id"], hydrate=True) as view:
            output = io.BytesIO()
            with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
                for path in view.root.rglob("*"):
                    if path.is_file() and not path.is_symlink() and ".locks" not in path.parts and "__pycache__" not in path.parts:
                        archive.write(path, path.relative_to(view.root).as_posix())
            output.seek(0)
            return send_file(output, mimetype="application/zip", as_attachment=True, download_name="comicperfect-workspace.zip")

    @app.get("/api/readyz")
    def ready():
        with db.engine.connect() as connection:
            connection.execute(select(workspaces.c.id).limit(1))
        return jsonify(status="ok")


def is_public_asset(path):
    return bool(re.fullmatch(r"/frontend/(?:js/[A-Za-z0-9_.-]+\.js|css/[A-Za-z0-9_.-]+\.css|assets/[A-Za-z0-9_.-]+\.woff2)", path)
                or path in {"/assets/brand/comicperfect-logo.png", "/assets/favicon.jpeg"})


def public_file(path):
    from runtime_paths import resource_root
    if not is_public_asset("/" + path):
        abort(404)
    root = resource_root().resolve()
    filename = (root / path).resolve()
    if not filename.is_relative_to(root) or not filename.is_file():
        abort(404)
    return send_file(filename)
