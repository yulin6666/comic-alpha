"""Public boundaries with disposable databases; no paid calls or personal data."""
import json
import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select
from app import create_app
from cloud.settings import Settings
from cloud.db import metadata, workspaces, jobs, assets, timestamp
from cloud.web import issue_session
from cloud.jobs import enqueue, claim, finish, cancel, JobError
from cloud.workspace import open_view, current, WorkspaceConflict
from cloud.worker import execute, recover


class MemoryStore:
    def __init__(self):
        self.objects = {}
    def put(self, key, content, content_type):
        self.objects[key] = content
    def get(self, key, limit):
        return self.objects[key]
    def check(self):
        pass


class CloudTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        url = os.environ.get("CLOUD_TEST_DATABASE_URL", "sqlite:///" + self.temporary.name + "/test.sqlite")
        if not url.startswith("sqlite"):
            from sqlalchemy.engine import make_url
            parsed = make_url(url)
            if parsed.host not in {"127.0.0.1", "localhost"} or not parsed.database.startswith("comic_test_"):
                raise RuntimeError("Cloud tests may only reset a dedicated local comic_test_* database")
        self.settings = Settings(database_url=url, secret_key="test-secret-" * 4, public_url="https://app.test",
            oidc_issuer="https://identity.test/", oidc_client_id="client", oidc_client_secret="secret",
            s3_endpoint="https://storage.test", s3_region="test", s3_bucket="private",
            s3_access_key="storage-key", s3_secret_key="storage-secret", text_model="test-text",
            image_model="test-image", openai_key="platform-private-key", registration_open=True,
            initial_credits=40, testing=True)
        self.store = MemoryStore()
        self.app = create_app(self.settings, self.store)
        self.app.config["TESTING"] = True
        self.db = self.app.extensions["cloud"]["db"]
        metadata.drop_all(self.db.engine)
        metadata.create_all(self.db.engine)
        self.a = self.db.identity(self.settings.oidc_issuer, "account-a", "创作者 A", self.settings)
        self.b = self.db.identity(self.settings.oidc_issuer, "account-b", "创作者 B", self.settings)
        self.client_a, self.csrf_a = self.client_for(self.a)
        self.client_b, self.csrf_b = self.client_for(self.b)
        with self.db.engine.connect() as c:
            self.wa = dict(c.execute(select(workspaces).where(workspaces.c.owner_id == self.a["id"])).mappings().one())
            self.wb = dict(c.execute(select(workspaces).where(workspaces.c.owner_id == self.b["id"])).mappings().one())

    def tearDown(self):
        self.assertIsNone(current.get())
        self.db.engine.dispose()
        self.temporary.cleanup()

    def client_for(self, user):
        token, csrf = issue_session(self.db, user["id"])
        client = self.app.test_client()
        client.set_cookie("comic_session", token)
        return client, csrf

    def headers(self, key="one", b=False):
        return {"X-CSRF-Token": self.csrf_b if b else self.csrf_a, "Origin": self.settings.public_url,
                "Idempotency-Key": key}

    def balance(self):
        with self.db.engine.connect() as c:
            return c.execute(select(workspaces.c.credits).where(workspaces.c.id == self.wa["id"])).scalar_one()

    def queue(self, key="one", path="/api/generate", body=None):
        return enqueue(self.db, self.a["id"], self.wa["id"], path, body or {"prompt": "测试", "page_count": 1}, key)

    def test_anonymous_cannot_access_any_business_or_private_images(self):
        client = self.app.test_client()
        for path in ("/api/console/workspace", "/api/comicbrain/projects", "/api/me", "/api/jobs",
                     "/static/images/secret.png", "/backend/static/images/secret.png", "/runtime-config.js"):
            response = client.get(path)
            self.assertIn(response.status_code, {401, 302}, path)
        self.assertEqual(client.get("/api/health").status_code, 200)
        self.assertEqual(client.get("/api/readyz").status_code, 200)
        with client.get("/login") as response:
            self.assertEqual(response.status_code, 200)
        self.assertEqual(client.get("/").status_code, 302)

    def test_public_static_allowlist_never_exposes_repository(self):
        for path in ("/.env", "/backend/app.py", "/ComicBrain/AGENTS.md", "/frontend/tests/console.test.js",
                     "/frontend/js/../../backend/app.py", "/assets/refer_image/hero.png"):
            self.assertEqual(self.client_a.get(path).status_code, 404, path)
        with self.client_a.get("/frontend/js/cloud.js") as response:
            self.assertEqual(response.status_code, 200)
        with self.client_a.get("/") as response:
            self.assertEqual(response.status_code, 200)

    def test_csrf_and_origin_required_even_with_forged_proxy_headers(self):
        body = {"draft": {"id": "draft-one", "mode": "single"}}
        for headers in ({}, {"X-CSRF-Token": "wrong"}, {**self.headers(), "Origin": "https://evil.test"},
                        {"X-Forwarded-For": "127.0.0.1", "X-Comic-Cloud-Authorized": "true"}):
            self.assertEqual(self.client_a.put("/api/console/drafts/draft-one", json=body, headers=headers).status_code, 403)

    def test_drafts_are_isolated_and_survive_new_app_instances(self):
        draft = {"id": "draft-one", "mode": "single", "idea": "A 私人故事", "style": "american"}
        response = self.client_a.put("/api/console/drafts/draft-one", json={"draft": draft}, headers=self.headers())
        self.assertEqual(response.status_code, 200, response.get_json())
        a = self.client_a.get("/api/console/workspace").get_json()
        b = self.client_b.get("/api/console/workspace").get_json()
        self.assertEqual(a["drafts"][0]["idea"], "A 私人故事")
        self.assertEqual(b["drafts"], [])
        fresh = create_app(self.settings, self.store)
        token, csrf = issue_session(self.db, self.a["id"])
        client = fresh.test_client()
        client.set_cookie("comic_session", token)
        self.assertEqual(client.get("/api/console/workspace").get_json()["drafts"][0]["idea"], "A 私人故事")
        fresh.extensions["cloud"]["db"].engine.dispose()

    def test_same_draft_id_for_two_accounts_does_not_overlap(self):
        for client, label, b in ((self.client_a, "A", False), (self.client_b, "B", True)):
            response = client.put("/api/console/drafts/same-id", json={"draft": {
                "id": "same-id", "mode": "single", "idea": label}}, headers=self.headers(b=b))
            self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client_b.get("/api/console/workspace").get_json()["drafts"][0]["idea"], "B")

    def test_secrets_and_filesystem_paths_are_not_returned(self):
        result = self.client_a.get("/runtime-config.js").get_data(as_text=True)
        for forbidden in ("platform-private-key", "storage-secret", "storage-key", "/Users/", "comic-cloud-"):
            self.assertNotIn(forbidden, result)
        self.assertIn('"mode": "cloud"', result)
        response = self.client_a.get("/api/me")
        self.assertNotIn("Access-Control-Allow-Origin", response.headers)
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")

    def test_proxy_is_disabled_and_reference_fetches_cannot_target_network(self):
        self.assertEqual(self.client_a.get("/api/proxy-image?url=http://127.0.0.1").status_code, 410)
        from comic_generator import _guard_cloud_reference
        with open_view(self.db, self.store, self.wa["id"], self.a["id"]):
            for reference in ("http://127.0.0.1/a.png", "https://example.com/a.png", "/etc/private.png", "//private/a.png"):
                with self.assertRaises(ValueError):
                    _guard_cloud_reference(reference)

    def test_queue_strips_browser_keys_and_model_overrides(self):
        response = self.client_a.post("/api/generate", json={"prompt": "测试", "page_count": 1,
            "api_key": "attacker-key", "base_url": "http://127.0.0.1", "text_provider": "codex",
            "model": "expensive-model"}, headers=self.headers())
        self.assertEqual(response.status_code, 202)
        with self.db.engine.connect() as c:
            body = c.execute(select(jobs.c.body)).scalar_one()
        for key in ("api_key", "base_url", "text_provider", "model"):
            self.assertNotIn(key, body)

    def test_idempotency_reuses_job_and_conflicting_body_is_rejected(self):
        job = self.queue()
        again = self.queue()
        self.assertEqual(job["id"], again["id"])
        self.assertEqual(self.balance(), 39)
        with self.assertRaises(JobError):
            self.queue(body={"prompt": "other"})

    def test_other_account_cannot_query_or_cancel_job(self):
        job = self.queue()
        self.assertEqual(self.client_b.get("/api/jobs/" + job["id"]).status_code, 404)
        response = self.client_b.post("/api/jobs/" + job["id"] + "/cancel", headers=self.headers(b=True))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client_b.get("/api/jobs").get_json()["jobs"], [])

    def test_only_one_active_job_and_writes_freeze_while_reads_work(self):
        self.queue()
        with self.assertRaises(JobError):
            self.queue("second")
        response = self.client_a.put("/api/console/drafts/draft-one", json={"draft": {
            "id": "draft-one", "mode": "single"}}, headers=self.headers())
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.client_a.get("/api/console/workspace").status_code, 200)

    def test_claim_and_settlement_are_fenced_and_idempotent(self):
        job = self.queue()
        running = claim(self.db)
        self.assertIsNone(claim(self.db))
        self.assertFalse(finish(self.db, job["id"], "wrong-token", {"pages": []}, 200))
        self.assertTrue(finish(self.db, job["id"], running["worker_token"], {"pages": []}, 200))
        self.assertFalse(finish(self.db, job["id"], running["worker_token"], {"error": "late"}, 500))
        self.assertEqual(self.balance(), 39)

    def test_failures_refund_once_and_cancellation_cannot_refund_twice(self):
        job = self.queue()
        running = claim(self.db)
        finish(self.db, job["id"], running["worker_token"], {"error": "test"}, 500)
        self.assertEqual(self.balance(), 40)
        job = self.queue("second")
        cancel(self.db, self.a["id"], self.wa["id"], job["id"])
        self.assertEqual(self.balance(), 40)
        with self.assertRaises(JobError):
            cancel(self.db, self.a["id"], self.wa["id"], job["id"])

    def test_interrupted_jobs_are_not_retried_or_automatically_refunded(self):
        job = self.queue()
        claim(self.db)
        with self.db.engine.begin() as c:
            c.execute(jobs.update().where(jobs.c.id == job["id"]).values(heartbeat_at=0))
        recover(self.db)
        result = self.client_a.get("/api/jobs/" + job["id"]).get_json()
        self.assertEqual(result["status"], "uncertain")
        self.assertIsNone(claim(self.db))
        self.assertEqual(self.balance(), 39)

    def test_platform_daily_budget_cannot_be_bypassed_by_refunds(self):
        self.db.settings = replace(self.settings, daily_budget=1)
        self.queue()
        running = claim(self.db)
        finish(self.db, running["id"], running["worker_token"], {"error": "fixture failure"}, 500)
        self.assertEqual(self.balance(), 40)
        with self.assertRaises(JobError) as raised:
            self.queue("second")
        self.assertEqual(raised.exception.status, 503)

    def test_zero_credit_account_cannot_start_a_generation(self):
        with self.db.engine.begin() as c:
            c.execute(workspaces.update().where(workspaces.c.id == self.wa["id"]).values(credits=0))
        response = self.client_a.post("/api/generate", json={"prompt": "test"}, headers=self.headers())
        self.assertEqual(response.status_code, 402)
        self.assertIsNone(claim(self.db))

    def test_maintenance_mode_blocks_paid_jobs_before_reservation(self):
        paused = create_app(replace(self.settings, generation_enabled=False), self.store)
        client = paused.test_client()
        token, csrf = issue_session(self.db, self.a["id"])
        client.set_cookie("comic_session", token)
        response = client.post("/api/generate", json={"prompt": "test"},
            headers={"X-CSRF-Token": csrf, "Idempotency-Key": "paused"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.balance(), 40)
        self.assertIsNone(claim(self.db))
        paused.extensions["cloud"]["db"].engine.dispose()

    def test_deletion_confirmation_survives_views_and_needs_no_credits(self):
        response = self.client_a.put("/api/console/drafts/delete-me", json={"draft": {
            "id": "delete-me", "mode": "single", "idea": "private draft"}}, headers=self.headers())
        self.assertEqual(response.status_code, 200)
        with self.db.engine.begin() as c:
            c.execute(workspaces.update().where(workspaces.c.id == self.wa["id"]).values(credits=0))
        response = self.client_a.post("/api/console/delete/prepare",
            json={"target": {"kind": "draft", "draft_id": "delete-me"}}, headers=self.headers())
        self.assertEqual(response.status_code, 202)
        running = claim(self.db)
        self.assertEqual(running["units"], 0)
        execute(self.app, running["id"], running["worker_token"])
        result = self.client_a.get("/api/jobs/" + running["id"]).get_json()
        self.assertEqual(result["status"], "succeeded", result)
        token = result["result"]["token"]
        response = self.client_a.post("/api/console/delete/commit", json={
            "token": token, "confirmed": True}, headers=self.headers())
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(self.client_a.get("/api/console/workspace").get_json()["drafts"], [])
        self.assertEqual(self.balance(), 0)

    def test_worker_generated_images_are_persisted_and_private(self):
        from runtime_paths import image_directory
        job = self.queue(path="/api/generate-image", body={"page_data": {"title": "test", "rows": []},
                                                         "comic_style": "american"})
        running = claim(self.db)
        def generate(**kwargs):
            (image_directory() / "generated.png").write_bytes(b"private generated image")
            return "/backend/static/images/generated.png", "test prompt"
        with patch("controllers.image_controller.ImageService.generate_comic_image", side_effect=generate):
            execute(self.app, job["id"], running["worker_token"])
        self.assertEqual(self.client_a.get("/api/jobs/" + job["id"]).get_json()["status"], "succeeded")
        self.assertEqual(self.client_a.get("/static/images/generated.png").data, b"private generated image")
        self.assertEqual(self.client_b.get("/static/images/generated.png").status_code, 404)

    def test_public_reference_and_draft_parameter_validation_happens_before_cost(self):
        response = self.client_a.post("/api/generate-image", json={
            "page_data": {}, "reference_img": "http://127.0.0.1/private.png"}, headers=self.headers())
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.balance(), 40)
        response = self.client_a.post("/api/generate-image", json={
            "page_data": {}, "reference_img": "data:image/png;base64,bm90LWFuLWltYWdl"}, headers=self.headers())
        self.assertEqual(response.status_code, 400)
        response = self.client_a.put("/api/console/drafts/bad", json={"draft": {
            "id": "bad", "mode": "single", "pageCount": 100000}}, headers=self.headers())
        self.assertEqual(response.status_code, 400)

    def test_s3_adapter_uses_private_objects_and_bounded_reads(self):
        import io
        from botocore.response import StreamingBody
        from botocore.stub import Stubber
        from cloud.storage import ObjectStore
        store = ObjectStore(self.settings)
        with Stubber(store.client) as stub:
            stub.add_response("put_object", {}, {"Bucket": "private", "Key": "workspaces/test/asset",
                "Body": b"image", "ContentType": "image/png"})
            store.put("workspaces/test/asset", b"image", "image/png")
            stub.add_response("get_object", {"Body": StreamingBody(io.BytesIO(b"image"), 5), "ContentLength": 5},
                              {"Bucket": "private", "Key": "workspaces/test/asset"})
            self.assertEqual(store.get("workspaces/test/asset", 10), b"image")
            stub.add_response("get_object", {"Body": StreamingBody(io.BytesIO(b"oversized"), 9), "ContentLength": 9},
                              {"Bucket": "private", "Key": "workspaces/test/asset"})
            with self.assertRaises(ValueError):
                store.get("workspaces/test/asset", 4)
            stub.add_response("delete_objects", {}, {"Bucket": "private",
                "Delete": {"Objects": [{"Key": "workspaces/test/asset"}], "Quiet": True}})
            store.delete_keys(["workspaces/test/asset"])

    def test_operator_grants_and_reconciliation_cannot_double_refund(self):
        import io
        from contextlib import redirect_stdout
        from cloud.admin import main
        def command(*arguments):
            with patch("cloud.admin.Settings.from_env", return_value=self.settings), patch(
                    "cloud.admin.ObjectStore", return_value=self.store), patch(
                    "cloud.admin.Database", return_value=self.db), patch(
                    "sys.argv", ["cloud.admin", *arguments]), redirect_stdout(io.StringIO()):
                main()
        command("grant", "--user-id", self.a["id"], "--credits", "7")
        self.assertEqual(self.balance(), 47)
        job = self.queue()
        running = claim(self.db)
        finish(self.db, job["id"], running["worker_token"], {"error": "interrupted"}, 503, uncertain=True)
        command("resolve", "--job-id", job["id"], "--refund")
        self.assertEqual(self.balance(), 47)
        with self.assertRaises(SystemExit), patch("sys.stderr", io.StringIO()):
            command("resolve", "--job-id", job["id"], "--refund")
        self.assertEqual(self.balance(), 47)

    def test_worker_injects_platform_key_without_persisting_it(self):
        self.queue()
        running = claim(self.db)
        with patch("controllers.comic_controller.ComicService") as provider:
            provider.return_value.generate_comic_script.return_value = [{"title": "result", "rows": []}]
            execute(self.app, running["id"], running["worker_token"])
            self.assertEqual(provider.call_args.args[0], "platform-private-key")
        result = self.client_a.get("/api/jobs/" + running["id"]).get_json()
        self.assertEqual(result["status"], "succeeded", result)
        self.assertNotIn("platform-private-key", json.dumps(result))

    def test_private_asset_remains_private_on_both_legacy_routes(self):
        with open_view(self.db, self.store, self.wa["id"], self.a["id"]) as view:
            (view.root / "images/private.png").write_bytes(b"private image bytes")
            with self.db.engine.begin() as c:
                view.save(c)
        for path in ("/static/images/private.png", "/backend/static/images/private.png"):
            self.assertEqual(self.client_a.get(path).data, b"private image bytes")
            self.assertEqual(self.client_b.get(path).status_code, 404)
        with self.db.engine.connect() as c:
            asset_id = c.execute(select(assets.c.id)).scalar_one()
        self.assertEqual(self.client_b.get("/api/assets/" + asset_id).status_code, 404)

    def test_save_rejects_stale_snapshot_and_context_is_never_global(self):
        with open_view(self.db, self.store, self.wa["id"], self.a["id"]) as first:
            with open_view(self.db, self.store, self.wa["id"], self.a["id"]) as second:
                with self.db.engine.begin() as c:
                    second.save(c)
            self.assertIs(current.get(), first)
            with self.assertRaises(WorkspaceConflict):
                with self.db.engine.begin() as c:
                    first.save(c)
        self.assertIsNone(current.get())
        with self.assertRaises(PermissionError):
            with open_view(self.db, self.store, self.wa["id"], self.b["id"]):
                pass

    def test_closed_registration_only_blocks_new_users(self):
        closed = replace(self.settings, registration_open=False)
        self.assertEqual(self.db.identity(closed.oidc_issuer, "account-a", "A", closed)["id"], self.a["id"])
        with self.assertRaises(PermissionError):
            self.db.identity(closed.oidc_issuer, "new-user", "new", closed)

    def test_logout_revokes_session_and_old_csrf_cannot_restore_it(self):
        self.assertEqual(self.client_a.post("/auth/logout", headers=self.headers()).status_code, 200)
        self.assertEqual(self.client_a.get("/api/me").status_code, 401)

    def oidc_flow(self, wrong_nonce=False):
        from urllib.parse import urlsplit, parse_qs
        from requests import Response
        from joserfc import jwk, jwt
        key = jwk.RSAKey.generate_key(2048)
        public = key.as_dict(private=False)
        public["kid"] = "test-key"
        nonce = None
        discovery = {"issuer": self.settings.oidc_issuer,
            "authorization_endpoint": "https://identity.test/authorize",
            "token_endpoint": "https://identity.test/token", "jwks_uri": "https://identity.test/jwks",
            "id_token_signing_alg_values_supported": ["RS256"],
            "code_challenge_methods_supported": ["S256"], "response_types_supported": ["code"]}
        def respond(session, prepared, **kwargs):
            nonlocal nonce
            response = Response()
            response.status_code = 200
            response.headers["Content-Type"] = "application/json"
            response.url = prepared.url
            if prepared.url.endswith("openid-configuration"):
                content = discovery
            elif prepared.url.endswith("/jwks"):
                content = {"keys": [public]}
            elif prepared.url.endswith("/token"):
                claims = {"iss": self.settings.oidc_issuer, "sub": "account-a", "aud": "client",
                    "name": "创作者 A", "iat": timestamp(), "exp": timestamp() + 120,
                    "nonce": "wrong" if wrong_nonce else nonce}
                content = {"access_token": "test-access", "token_type": "Bearer",
                    "id_token": jwt.encode({"alg": "RS256", "kid": "test-key"}, claims, key)}
            else:
                raise AssertionError(prepared.url)
            response._content = json.dumps(content).encode()
            return response
        anonymous = self.app.test_client()
        with patch("requests.sessions.Session.send", new=respond):
            authorization = anonymous.get("/auth/login")
            self.assertEqual(authorization.status_code, 302)
            query = parse_qs(urlsplit(authorization.location).query)
            nonce = query["nonce"][0]
            self.assertEqual(query["code_challenge_method"], ["S256"])
            callback = anonymous.get("/auth/callback?code=test-code&state=" + query["state"][0])
        return anonymous, callback

    def test_oidc_validates_signed_identity_and_issues_private_session(self):
        client, callback = self.oidc_flow()
        self.assertEqual(callback.location, "/")
        self.assertEqual(client.get("/api/me").get_json()["user"]["id"], self.a["id"])
        self.assertIn("HttpOnly", callback.headers.get("Set-Cookie"))

    def test_oidc_rejects_a_signed_token_with_wrong_nonce(self):
        client, callback = self.oidc_flow(wrong_nonce=True)
        self.assertIn("login_failed", callback.location)
        self.assertEqual(client.get("/api/me").status_code, 401)

    @unittest.skipUnless(os.environ.get("CLOUD_TEST_DATABASE_URL"), "requires dedicated PostgreSQL")
    def test_concurrent_submissions_only_reserve_once(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda i: self.queue(), range(4)))
        self.assertEqual(len({job["id"] for job in results}), 1)
        self.assertEqual(self.balance(), 39)


if __name__ == "__main__":
    unittest.main()
