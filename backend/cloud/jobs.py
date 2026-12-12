"""Durable PostgreSQL queue with atomic quota reservation and fenced results.

One active generation per personal workspace prevents autosaves from racing a
canon operation. Reads remain available. Running tasks are never blindly retried:
an interrupted provider request may already have incurred a charge.
"""
import hashlib
import json
from datetime import datetime, timezone
from sqlalchemy import select, insert
from cloud.db import jobs, workspaces, workspace_summary, usage, budgets, identifier, timestamp

AI_PATHS = frozenset({
    "/api/generate", "/api/generate-image", "/api/generate-cover",
    "/api/generate-xiaohongshu", "/api/generate-session-title", "/api/optimize-prompt",
    "/api/console/plan", "/api/console/storyboard", "/api/console/assistant",
    "/api/console/reference/search", "/api/console/canon/prepare", "/api/console/canon/save",
    "/api/console/retrospective", "/api/console/delete/prepare",
})


class JobError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def units_for(path, body):
    if path == "/api/console/delete/prepare" and isinstance(body.get("target"), dict) and body["target"].get("kind") != "chapter":
        return 0
    if path in {"/api/generate-image", "/api/generate-cover"}:
        return 5
    if path in {"/api/console/canon/save", "/api/console/canon/prepare"}:
        return 5
    count = body.get("chapter_count", body.get("page_count", 1))
    if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= 5:
        raise JobError("单次生成数量必须在 1–5 之间。")
    return max(1, count * (3 if path == "/api/console/plan" else 1))


def enqueue(db, user_id, workspace_id, path, body, key):
    if path not in AI_PATHS:
        raise JobError("不支持的任务类型。")
    if not key or len(key) > 128:
        raise JobError("生成请求需要有效的 Idempotency-Key。")
    serialized = json.dumps({"path": path, "body": body}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(serialized.encode()).hexdigest()
    units = units_for(path, body)
    with db.engine.begin() as connection:
        workspace = connection.execute(select(*workspace_summary).where(workspaces.c.id == workspace_id,
            workspaces.c.owner_id == user_id).with_for_update()).mappings().first()
        if not workspace:
            raise JobError("未找到创作空间。", 404)
        previous = connection.execute(select(jobs).where(jobs.c.workspace_id == workspace_id,
            jobs.c.idempotency_key == key)).mappings().first()
        if previous:
            if previous["body_hash"] != digest:
                raise JobError("同一幂等键不能提交不同的内容。", 409)
            return dict(previous)
        if workspace["active_job"]:
            raise JobError("空间中已有生成任务，请等待完成后继续。", 409)
        if workspace["credits"] < units:
            raise JobError("可用额度不足，请联系管理员增加额度。", 402)
        day = datetime.now(timezone.utc).date().isoformat()
        db.insert_ignore(connection, budgets, {"day": day, "units": 0})
        budget = connection.execute(select(budgets).where(budgets.c.day == day).with_for_update()).mappings().one()
        if units and budget["units"] + units > db.settings.daily_budget:
            raise JobError("今日生成服务已达到预算上限，请稍后再试。", 503)
        job_id = identifier()
        data = dict(id=job_id, workspace_id=workspace_id, user_id=user_id, path=path, body=body,
                    idempotency_key=key, body_hash=digest, status="queued", units=units, created_at=timestamp())
        connection.execute(insert(jobs).values(**data))
        connection.execute(insert(usage).values(job_id=job_id, workspace_id=workspace_id, units=units, state="reserved"))
        connection.execute(workspaces.update().where(workspaces.c.id == workspace_id).values(
            credits=workspace["credits"] - units, active_job=job_id))
        connection.execute(budgets.update().where(budgets.c.day == day).values(units=budget["units"] + units))
        return data


def claim(db):
    with db.engine.begin() as connection:
        job = connection.execute(select(jobs).where(jobs.c.status == "queued").order_by(jobs.c.created_at, jobs.c.id)
                                 .with_for_update(skip_locked=True).limit(1)).mappings().first()
        if not job:
            return None
        token = identifier()
        connection.execute(jobs.update().where(jobs.c.id == job["id"]).values(
            status="running", worker_token=token, started_at=timestamp(), heartbeat_at=timestamp()))
        return {**job, "status": "running", "worker_token": token}


def finish(db, job_id, token, result, status, view=None, uncertain=False):
    with db.engine.begin() as connection:
        # Always lock workspace before job: same order as enqueue / cancel.
        identity = connection.execute(select(jobs.c.workspace_id).where(jobs.c.id == job_id)).scalar_one()
        workspace = connection.execute(select(*workspace_summary).where(workspaces.c.id == identity).with_for_update()).mappings().one()
        job = connection.execute(select(jobs).where(jobs.c.id == job_id).with_for_update()).mappings().one()
        if job["status"] != "running" or job["worker_token"] != token or workspace["active_job"] != job_id:
            return False
        success = 200 <= status < 300 and not uncertain
        if success and view:
            view.save(connection, job_id=job_id)
        state = "succeeded" if success else "uncertain" if uncertain else "failed"
        connection.execute(jobs.update().where(jobs.c.id == job_id).values(
            status=state, result=result, http_status=status, finished_at=timestamp()))
        refund = job["units"] if state == "failed" else 0
        connection.execute(workspaces.update().where(workspaces.c.id == identity).values(
            active_job=None, credits=workspace["credits"] + refund))
        connection.execute(usage.update().where(usage.c.job_id == job_id).values(
            state="consumed" if success else "review" if uncertain else "refunded"))
        return True


def cancel(db, user_id, workspace_id, job_id):
    with db.engine.begin() as connection:
        workspace = connection.execute(select(*workspace_summary).where(workspaces.c.id == workspace_id,
            workspaces.c.owner_id == user_id).with_for_update()).mappings().one()
        job = connection.execute(select(jobs).where(jobs.c.id == job_id, jobs.c.workspace_id == workspace_id,
            jobs.c.user_id == user_id).with_for_update()).mappings().first()
        if not job:
            raise JobError("未找到任务。", 404)
        if job["status"] != "queued":
            raise JobError("仅排队中的任务可以取消，已发出的生成请求可能产生费用。", 409)
        connection.execute(jobs.update().where(jobs.c.id == job_id).values(status="cancelled", finished_at=timestamp(),
            http_status=409, result={"error": "任务已取消。"}))
        connection.execute(usage.update().where(usage.c.job_id == job_id).values(state="refunded"))
        connection.execute(workspaces.update().where(workspaces.c.id == workspace_id).values(
            active_job=None, credits=workspace["credits"] + job["units"]))


def public_job(row):
    return {key: row.get(key) for key in (
        "id", "path", "status", "units", "created_at", "started_at", "finished_at", "http_status", "result")}
