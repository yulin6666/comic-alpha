"""Request-local filesystem views, transactionally persisted to DB + private S3.

Existing canon/export algorithms keep their file format. No global environment
variables select a tenant. Executable scaffolding is immutable application code,
never restored from a user's database snapshot.
"""
import hashlib
import mimetypes
import shutil
import tempfile
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path, PurePosixPath
from sqlalchemy import select, insert, delete
from cloud.db import workspaces, workspace_summary, assets, identifier

current = ContextVar("cloud_workspace", default=None)
TEXT_ROOTS = {"wiki", "production"}
IGNORED_PARTS = {".locks", "__pycache__"}


class WorkspaceConflict(Exception):
    pass


def empty_files():
    from desktop_seed import write_seed
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        write_seed(root)
        return {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in root.rglob("*.md")}


def safe_path(root, relative):
    path = PurePosixPath(relative)
    if not relative or path.is_absolute() or ".." in path.parts or "\\" in relative:
        raise ValueError("Invalid workspace path")
    destination = (root / relative).resolve()
    if not destination.is_relative_to(root.resolve()):
        raise ValueError("Workspace path escapes its owner")
    return destination


class View:
    def __init__(self, db, store, row, root, asset_rows, hydrate):
        self.db, self.store, self.row, self.root = db, store, row, root
        self.assets = {a["path"]: a for a in asset_rows}
        self.hydrate = hydrate
        self.id = row["id"]
        self.owner_id = row["owner_id"]

    def save(self, connection, job_id=None):
        row = connection.execute(select(*workspace_summary).where(workspaces.c.id == self.id).with_for_update()).mappings().one()
        if row["revision"] != self.row["revision"] or row["active_job"] != job_id:
            raise WorkspaceConflict("空间已更新或有生成任务正在运行，请刷新后重试。")
        files, binaries, total, text_size = {}, {}, 0, 0
        for path in self.root.rglob("*"):
            relative = path.relative_to(self.root).as_posix()
            parts = PurePosixPath(relative).parts
            if any(part in IGNORED_PARTS for part in parts) or parts[0] not in {"wiki", "production", "images"}:
                continue
            if path.is_symlink():
                raise ValueError("Workspace symlinks cannot be persisted")
            if not path.is_file():
                continue
            if path.suffix.lower() in {".md", ".json"} and parts[0] != "images":
                content = path.read_text(encoding="utf-8")
                files[relative] = content
                total += len(content.encode("utf-8"))
                text_size += len(content.encode("utf-8"))
            elif path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
                if relative in self.assets and not self.hydrate and path.stat().st_size == 0:
                    binaries[relative] = None
                    total += self.assets[relative]["size"]
                else:
                    size = path.stat().st_size
                    if size > 20 * 1024 * 1024:
                        raise ValueError("单张图片不能超过 20 MB")
                    binaries[relative] = path.read_bytes()
                    total += size
            else:
                raise ValueError("Unsupported workspace file type")
        if text_size > 8 * 1024 * 1024 or len(files) > 2000 or len(binaries) > 200:
            raise ValueError("空间文档或图片数量已达到上限，请导出并整理作品。")
        if total > self.db.settings.workspace_limit:
            raise ValueError("创作空间已达到容量上限，请删除不需要的作品。")
        # Preserve the immutable index seed; application code is never data.
        if (self.root / "index.md").is_file():
            files["index.md"] = (self.root / "index.md").read_text(encoding="utf-8")
        for relative, content in binaries.items():
            existing = self.assets.get(relative)
            if content is None:
                continue
            digest = hashlib.sha256(content).hexdigest()
            if existing and digest == existing["sha256"]:
                continue
            asset_id = identifier()
            key = f"workspaces/{self.id}/{asset_id}"
            content_type = mimetypes.guess_type(relative)[0] or "application/octet-stream"
            self.store.put(key, content, content_type)
            if existing:
                connection.execute(delete(assets).where(assets.c.id == existing["id"], assets.c.workspace_id == self.id))
            connection.execute(insert(assets).values(id=asset_id, workspace_id=self.id, path=relative,
                object_key=key, content_type=content_type, size=len(content), sha256=digest))
        for relative, asset in self.assets.items():
            if relative not in binaries:
                connection.execute(delete(assets).where(assets.c.id == asset["id"], assets.c.workspace_id == self.id))
        connection.execute(workspaces.update().where(workspaces.c.id == self.id).values(files=files, revision=row["revision"] + 1))


@contextmanager
def open_view(db, store, workspace_id, owner_id, hydrate=False):
    from runtime_paths import resource_root
    with db.engine.connect() as connection:
        row = connection.execute(select(workspaces).where(workspaces.c.id == workspace_id, workspaces.c.owner_id == owner_id)).mappings().first()
        if row is None:
            raise PermissionError("Workspace not found")
        row = dict(row)
        asset_rows = [dict(a) for a in connection.execute(select(assets).where(assets.c.workspace_id == workspace_id)).mappings()]
    with tempfile.TemporaryDirectory(prefix="comic-cloud-") as temporary:
        root = Path(temporary).resolve()
        # Only tracked, reusable scaffolding, never the repository's private vault.
        shutil.copytree(resource_root() / "ComicBrain/.agents", root / ".agents",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copyfile(resource_root() / "ComicBrain/AGENTS.md", root / "AGENTS.md")
        for relative, content in row["files"].items():
            destination = safe_path(root, relative)
            if PurePosixPath(relative).parts[0] not in TEXT_ROOTS and relative != "index.md":
                raise ValueError("Invalid persisted text path")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(content, encoding="utf-8")
        (root / "images").mkdir(exist_ok=True)
        for asset in asset_rows:
            destination = safe_path(root, asset["path"])
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(store.get(asset["object_key"], 20 * 1024 * 1024) if hydrate else b"")
        view = View(db, store, row, root, asset_rows, hydrate)
        token = current.set(view)
        try:
            yield view
        finally:
            current.reset(token)
