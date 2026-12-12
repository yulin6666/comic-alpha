"""Operator-only commands, run over Railway SSH; no public admin endpoint."""
import argparse
import json
from sqlalchemy import select, delete, func
from cloud.db import Database, users, workspaces, jobs, sessions, rates, usage, assets, timestamp
from cloud.settings import Settings
from cloud.storage import ObjectStore


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    sub.add_parser("users")
    sub.add_parser("status")
    grant = sub.add_parser("grant")
    grant.add_argument("--user-id", required=True)
    grant.add_argument("--credits", required=True, type=int)
    resolve = sub.add_parser("resolve")
    resolve.add_argument("--job-id", required=True)
    resolve.add_argument("--refund", action="store_true")
    sub.add_parser("cleanup")
    revoke = sub.add_parser("revoke")
    revoke.add_argument("--user-id", required=True)
    purge = sub.add_parser("delete-user")
    purge.add_argument("--user-id", required=True)
    purge.add_argument("--confirm", required=True, help="Repeat the exact internal user id")
    gc = sub.add_parser("gc")
    gc.add_argument("--older-days", type=int, default=90)
    gc.add_argument("--apply", action="store_true", help="Actually delete; default only reports count")
    args = parser.parse_args()
    settings = Settings.from_env()
    db, store = Database(settings.database_url), ObjectStore(settings)
    if args.command == "check":
        with db.engine.connect() as connection:
            connection.execute(select(workspaces.c.id).limit(1))
        store.check()
        print("Database and private bucket: OK")
    elif args.command == "users":
        with db.engine.connect() as connection:
            rows = connection.execute(select(users.c.id, users.c.name, workspaces.c.id.label("workspace_id"),
                workspaces.c.credits).join(workspaces, workspaces.c.owner_id == users.c.id)).mappings()
            for row in rows:
                print(json.dumps(dict(row), ensure_ascii=False))
    elif args.command == "status":
        with db.engine.connect() as connection:
            counts = dict(connection.execute(select(jobs.c.status, func.count()).group_by(jobs.c.status)).all())
            oldest = connection.execute(select(func.min(jobs.c.created_at)).where(jobs.c.status == "queued")).scalar()
        print(json.dumps({"jobs": counts, "oldest_queued_at": oldest, "now": timestamp()}))
    elif args.command == "grant":
        if args.credits < 1:
            parser.error("credits must be positive")
        with db.engine.begin() as connection:
            row = connection.execute(select(workspaces).where(workspaces.c.owner_id == args.user_id).with_for_update()).mappings().one()
            connection.execute(workspaces.update().where(workspaces.c.id == row["id"]).values(credits=row["credits"] + args.credits))
        print("Credits granted")
    elif args.command == "resolve":
        with db.engine.begin() as connection:
            identity = connection.execute(select(jobs.c.workspace_id).where(jobs.c.id == args.job_id)).scalar_one()
            workspace = connection.execute(select(workspaces).where(workspaces.c.id == identity).with_for_update()).mappings().one()
            job = connection.execute(select(jobs).where(jobs.c.id == args.job_id).with_for_update()).mappings().one()
            if job["status"] != "uncertain":
                parser.error("only uncertain jobs can be resolved")
            connection.execute(jobs.update().where(jobs.c.id == job["id"]).values(
                status="failed", http_status=503, result={"error": "中断任务已核对，请重新生成。"}))
            connection.execute(usage.update().where(usage.c.job_id == job["id"]).values(state="refunded" if args.refund else "consumed"))
            if args.refund:
                connection.execute(workspaces.update().where(workspaces.c.id == identity).values(credits=workspace["credits"] + job["units"]))
        print("Interrupted job resolved")
    elif args.command == "cleanup":
        with db.engine.begin() as connection:
            connection.execute(delete(sessions).where(sessions.c.expires_at < timestamp()))
            connection.execute(delete(rates).where(rates.c.expires_at < timestamp()))
        print("Expired sessions and counters removed")
    elif args.command == "revoke":
        with db.engine.begin() as connection:
            connection.execute(delete(sessions).where(sessions.c.user_id == args.user_id))
        print("User sessions revoked; disable their account at the identity provider to block future logins")
    elif args.command == "delete-user":
        if args.confirm != args.user_id:
            parser.error("confirm must match the exact internal user id")
        with db.engine.begin() as connection:
            workspace = connection.execute(select(workspaces).where(
                workspaces.c.owner_id == args.user_id).with_for_update()).mappings().one()
            if workspace["active_job"]:
                parser.error("wait for the active generation to finish or reconcile it first")
            keys = [item["Key"] for item in store.objects("workspaces/" + workspace["id"] + "/")]
            store.delete_keys(keys)
            connection.execute(delete(usage).where(usage.c.workspace_id == workspace["id"]))
            connection.execute(delete(jobs).where(jobs.c.workspace_id == workspace["id"]))
            connection.execute(delete(assets).where(assets.c.workspace_id == workspace["id"]))
            connection.execute(delete(sessions).where(sessions.c.user_id == args.user_id))
            connection.execute(delete(workspaces).where(workspaces.c.id == workspace["id"]))
            connection.execute(delete(users).where(users.c.id == args.user_id))
        print("Current application data removed; identity-provider account and retained backups are separate")
    elif args.command == "gc":
        if args.older_days < 1:
            parser.error("older-days must be positive")
        with db.engine.connect() as connection:
            referenced = set(connection.execute(select(assets.c.object_key)).scalars())
        cutoff = timestamp() - args.older_days * 86400
        orphaned = [item["Key"] for item in store.objects("workspaces/")
                    if item["Key"] not in referenced and item["LastModified"].timestamp() < cutoff]
        if args.apply:
            store.delete_keys(orphaned)
        print(json.dumps({"unreferenced_objects": len(orphaned), "deleted": args.apply}))


if __name__ == "__main__":
    main()
