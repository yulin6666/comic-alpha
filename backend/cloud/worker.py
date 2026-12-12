"""Run durable jobs in isolated subprocesses with a hard total deadline."""
import logging
import os
import signal
import subprocess
import sys
import time
from sqlalchemy import select
from cloud.db import jobs, timestamp
from cloud.jobs import claim, finish
from cloud.workspace import open_view

logger = logging.getLogger(__name__)


def execute(app, job_id, token):
    cloud = app.extensions["cloud"]
    db = cloud["db"]
    with db.engine.connect() as connection:
        job = connection.execute(select(jobs).where(jobs.c.id == job_id,
            jobs.c.worker_token == token, jobs.c.status == "running")).mappings().first()
    if not job:
        return
    try:
        with open_view(db, cloud["store"], job["workspace_id"], job["user_id"], hydrate=True) as view:
            with app.test_request_context(job["path"], method="POST", json=job["body"],
                    environ_overrides={"comic.cloud_job": True}):
                response = app.full_dispatch_request()
                status = response.status_code
                result = response.get_json(silent=True)
                if not isinstance(result, dict):
                    result, status = {"error": "生成服务未返回有效结果。"}, 502
                if status >= 500:
                    result = {"error": "生成服务暂时不可用，请稍后重试。", "code": "provider_failure"}
                finish(db, job_id, token, result, status, view=view if status < 300 else None)
    except Exception as error:
        logger.warning("Cloud job failed: id=%s type=%s", job_id, type(error).__name__)
        finish(db, job_id, token, {"error": "任务未完成，请刷新后重试。"}, 500)


def recover(db):
    cutoff = timestamp() - db.settings.job_timeout - 60
    with db.engine.connect() as connection:
        stale = list(connection.execute(select(jobs.c.id, jobs.c.worker_token).where(
            jobs.c.status == "running", jobs.c.heartbeat_at < cutoff)))
    for job_id, token in stale:
        finish(db, job_id, token, {"error": "任务被中断，结果和用量需要管理员核对。"}, 503, uncertain=True)


def run(app):
    db = app.extensions["cloud"]["db"]
    stopping = False
    child = None
    def stop(signum, frame):
        nonlocal stopping
        stopping = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    while not stopping:
        try:
            recover(db)
            job = claim(db)
        except Exception as error:
            logger.warning("Worker database unavailable: type=%s", type(error).__name__)
            time.sleep(3)
            continue
        if not job:
            time.sleep(1)
            continue
        child = subprocess.Popen([sys.executable, "-m", "cloud.worker", "--execute", job["id"], job["worker_token"]],
                                 start_new_session=True)
        deadline = time.monotonic() + db.settings.job_timeout
        last_heartbeat = 0
        while child.poll() is None and not stopping and time.monotonic() < deadline:
            if time.monotonic() - last_heartbeat >= 10:
                try:
                    with db.engine.begin() as connection:
                        connection.execute(jobs.update().where(jobs.c.id == job["id"],
                            jobs.c.worker_token == job["worker_token"], jobs.c.status == "running").values(heartbeat_at=timestamp()))
                except Exception as error:
                    logger.warning("Worker heartbeat delayed: type=%s", type(error).__name__)
                last_heartbeat = time.monotonic()
            time.sleep(1)
        if child.poll() is None:
            os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
        # A killed process may have sent a paid provider request; never retry automatically.
        try:
            finish(db, job["id"], job["worker_token"], {"error": "任务被中断，结果和用量需要管理员核对。"}, 503, uncertain=True)
        except Exception as error:
            logger.warning("Worker settlement deferred: type=%s", type(error).__name__)
        child = None


if __name__ == "__main__":
    from app import app
    if "cloud" not in app.extensions:
        raise SystemExit("Set APP_MODE=cloud to start the public worker")
    if len(sys.argv) == 4 and sys.argv[1] == "--execute":
        execute(app, sys.argv[2], sys.argv[3])
    else:
        run(app)
