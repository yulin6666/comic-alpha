"""PostgreSQL is the source of truth for identity, workspaces, jobs and quotas."""
import time
import uuid
from sqlalchemy import (MetaData, Table, Column, String, Integer, BigInteger,
                        ForeignKey, UniqueConstraint, JSON, create_engine, select, insert)

metadata = MetaData()
users = Table("cloud_users", metadata,
    Column("id", String(36), primary_key=True), Column("issuer", String(512), nullable=False),
    Column("subject", String(255), nullable=False), Column("name", String(160), nullable=False),
    Column("created_at", BigInteger, nullable=False), UniqueConstraint("issuer", "subject"))
workspaces = Table("cloud_workspaces", metadata,
    Column("id", String(36), primary_key=True),
    Column("owner_id", String(36), ForeignKey(users.c.id), nullable=False, unique=True),
    Column("name", String(120), nullable=False), Column("revision", Integer, nullable=False, default=0),
    Column("files", JSON, nullable=False), Column("credits", Integer, nullable=False, default=0),
    Column("active_job", String(36)), Column("created_at", BigInteger, nullable=False))
workspace_summary = tuple(column for column in workspaces.c if column.name != "files")
sessions = Table("cloud_sessions", metadata,
    Column("token_hash", String(64), primary_key=True),
    Column("user_id", String(36), ForeignKey(users.c.id), nullable=False, index=True),
    Column("csrf", String(64), nullable=False), Column("expires_at", BigInteger, nullable=False, index=True))
assets = Table("cloud_assets", metadata,
    Column("id", String(36), primary_key=True),
    Column("workspace_id", String(36), ForeignKey(workspaces.c.id), nullable=False, index=True),
    Column("path", String(768), nullable=False), Column("object_key", String(1024), nullable=False),
    Column("content_type", String(80), nullable=False), Column("size", BigInteger, nullable=False),
    Column("sha256", String(64), nullable=False), UniqueConstraint("workspace_id", "path"))
jobs = Table("cloud_jobs", metadata,
    Column("id", String(36), primary_key=True),
    Column("workspace_id", String(36), ForeignKey(workspaces.c.id), nullable=False, index=True),
    Column("user_id", String(36), ForeignKey(users.c.id), nullable=False),
    Column("path", String(160), nullable=False), Column("body", JSON, nullable=False),
    Column("idempotency_key", String(128), nullable=False), Column("body_hash", String(64), nullable=False),
    Column("status", String(20), nullable=False, index=True), Column("units", Integer, nullable=False),
    Column("result", JSON), Column("http_status", Integer), Column("worker_token", String(36)),
    Column("created_at", BigInteger, nullable=False), Column("started_at", BigInteger),
    Column("finished_at", BigInteger), Column("heartbeat_at", BigInteger),
    UniqueConstraint("workspace_id", "idempotency_key"))
usage = Table("cloud_usage", metadata,
    Column("job_id", String(36), ForeignKey(jobs.c.id), primary_key=True),
    Column("workspace_id", String(36), ForeignKey(workspaces.c.id), nullable=False, index=True),
    Column("units", Integer, nullable=False), Column("state", String(24), nullable=False))
budgets = Table("cloud_budgets", metadata,
    Column("day", String(10), primary_key=True), Column("units", Integer, nullable=False))
rates = Table("cloud_rates", metadata,
    Column("key", String(120), primary_key=True), Column("count", Integer, nullable=False),
    Column("expires_at", BigInteger, nullable=False, index=True))


def identifier():
    return str(uuid.uuid4())


def timestamp():
    return int(time.time())


class Database:
    def __init__(self, url):
        if url.startswith("postgres://"):
            url = "postgresql+psycopg://" + url[len("postgres://"):]
        elif url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://"):]
        options = {"pool_pre_ping": True}
        if not url.startswith("sqlite"):
            options.update(pool_size=5, max_overflow=5, pool_timeout=10,
                           connect_args={"connect_timeout": 10, "options": "-c statement_timeout=15000 -c lock_timeout=5000"})
        self.engine = create_engine(url, **options)

    def insert_ignore(self, connection, table, values):
        if self.engine.dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import insert as dialect_insert
        else:
            from sqlalchemy.dialects.sqlite import insert as dialect_insert
        connection.execute(dialect_insert(table).values(**values).on_conflict_do_nothing())

    def rate_limit(self, key, limit, window=60):
        bucket = timestamp() // window
        scoped = f"{key}:{bucket}"
        with self.engine.begin() as connection:
            self.insert_ignore(connection, rates, {"key": scoped, "count": 0, "expires_at": (bucket + 1) * window})
            row = connection.execute(select(rates).where(rates.c.key == scoped).with_for_update()).mappings().one()
            if row["count"] >= limit:
                return False
            connection.execute(rates.update().where(rates.c.key == scoped).values(count=row["count"] + 1))
        return True

    def identity(self, issuer, subject, name, settings):
        from cloud.workspace import empty_files
        with self.engine.begin() as connection:
            existing = connection.execute(select(users).where(users.c.issuer == issuer, users.c.subject == subject)).mappings().first()
            if existing:
                return dict(existing)
            if not settings.registration_open:
                raise PermissionError("注册暂未开放，请联系管理员。")
            user_id, workspace_id = identifier(), identifier()
            self.insert_ignore(connection, users, {"id": user_id, "issuer": issuer, "subject": subject,
                               "name": name[:160], "created_at": timestamp()})
            user = connection.execute(select(users).where(users.c.issuer == issuer, users.c.subject == subject)).mappings().one()
            if user["id"] == user_id:
                connection.execute(insert(workspaces).values(id=workspace_id, owner_id=user_id, name="我的创作空间",
                    revision=0, files=empty_files(), credits=settings.initial_credits, created_at=timestamp()))
            return dict(user)
