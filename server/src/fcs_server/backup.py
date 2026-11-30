"""Backup and restore of the PC backend (P4.3).

A backup is one zip file:
- `fcs.db`: a consistent copy of the SQLite database (SQLite online backup, safe while the backend runs):
  users, audit log, alarms, events, maps, route graphs, missions, parameter versions, uploaded AGV journals;
- `jwt_secret` (if kept in the data dir) and the config file (if one is used), so sign-ins and settings
  survive;
- `manifest.json`: format version, backend version, database schema revision, creation time, SHA-256 per file.

Restore needs the backend stopped (it refuses while something answers on the configured port). It checks every
checksum and refuses a backup from a newer database schema than this backend knows. Files it replaces are
moved to `<data_dir>/pre-restore-<UTC time>/` first, so a restore can be undone by hand. The next backend
start migrates an older database to the current schema.

CLI: `fcs-server backup [--out FILE]`, `fcs-server restore FILE [--force]`; REST: `GET /api/v1/admin/backup`.
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import socket
import sqlite3
import tempfile
import time
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .config import JWT_SECRET_FILE, Settings

FORMAT = 1
MANIFEST = "manifest.json"
DB_NAME = "fcs.db"
CONFIG_NAME = "fcs_server.toml"
PORT_CHECK_TIMEOUT_S = 0.5


class BackupError(Exception):
    pass


@dataclass(frozen=True)
class BackupInfo:
    created: float
    backend_version: str
    schema_revision: str
    files: dict[str, str]  # name -> sha256


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def head_revision() -> str:
    """Newest database schema revision this backend knows (Alembic head)."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from .db import MIGRATIONS_DIR

    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    head = ScriptDirectory.from_config(cfg).get_current_head()
    return head or ""


def _revisions() -> list[str]:
    """All known revisions, oldest first."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from .db import MIGRATIONS_DIR

    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    return [s.revision for s in reversed(list(ScriptDirectory.from_config(cfg).walk_revisions()))]


def _db_revision(db_file: Path) -> str:
    con = sqlite3.connect(db_file)
    try:
        row = con.execute("SELECT version_num FROM alembic_version").fetchone()
    except sqlite3.DatabaseError:
        return ""
    finally:
        con.close()
    return str(row[0]) if row else ""


def db_path(settings: Settings) -> Path:
    return settings.data_dir / settings.database_file


def create_bytes(
    settings: Settings, config_file: Path | None, backend_version: str
) -> tuple[bytes, BackupInfo]:
    """Build a backup zip in memory (the database is copied with SQLite's online backup)."""
    src = db_path(settings)
    if not src.exists():
        raise BackupError(f"no database at {src}")
    files: dict[str, bytes] = {}
    with tempfile.TemporaryDirectory(prefix="fcs_backup_") as tmp:
        copy = Path(tmp) / DB_NAME
        live, out = sqlite3.connect(src), sqlite3.connect(copy)
        try:
            live.backup(out)
        finally:
            out.close()
            live.close()
        files[DB_NAME] = copy.read_bytes()
        revision = _db_revision(copy)
    secret = settings.data_dir / JWT_SECRET_FILE
    if secret.exists():
        files[JWT_SECRET_FILE] = secret.read_bytes()
    if config_file is not None and config_file.exists():
        files[CONFIG_NAME] = config_file.read_bytes()
    info = BackupInfo(time.time(), backend_version, revision, {n: _sha256(b) for n, b in files.items()})
    manifest = {
        "format": FORMAT,
        "created": info.created,
        "backend_version": backend_version,
        "schema_revision": revision,
        "files": info.files,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(MANIFEST, json.dumps(manifest, indent=2))
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue(), info


def default_name(now: float | None = None) -> str:
    stamp = datetime.fromtimestamp(now if now is not None else time.time(), UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"fcs_backup_{stamp}.zip"


def create(settings: Settings, out: Path | None, config_file: Path | None, backend_version: str) -> Path:
    data, info = create_bytes(settings, config_file, backend_version)
    target = out if out is not None else Path.cwd() / default_name(info.created)
    if target.is_dir():
        target = target / default_name(info.created)
    target.write_bytes(data)
    return target


def read_manifest(z: zipfile.ZipFile) -> BackupInfo:
    try:
        raw = json.loads(z.read(MANIFEST))
    except (KeyError, ValueError) as exc:
        raise BackupError("not an FCS backup (no readable manifest.json)") from exc
    if raw.get("format") != FORMAT:
        raise BackupError(f"unsupported backup format {raw.get('format')!r}")
    info = BackupInfo(
        float(raw["created"]),
        str(raw.get("backend_version", "")),
        str(raw.get("schema_revision", "")),
        dict(raw["files"]),
    )
    for name, digest in info.files.items():
        try:
            data = z.read(name)
        except KeyError as exc:
            raise BackupError(f"backup is missing {name}") from exc
        if _sha256(data) != digest:
            raise BackupError(f"checksum mismatch for {name}: the backup file is damaged")
    if DB_NAME not in info.files:
        raise BackupError("backup has no database")
    return info


def backend_running(settings: Settings) -> bool:
    host = "127.0.0.1" if settings.bind_host in ("0.0.0.0", "") else settings.bind_host
    try:
        with socket.create_connection((host, settings.bind_port), timeout=PORT_CHECK_TIMEOUT_S):
            return True
    except OSError:
        return False


def restore(settings: Settings, backup: Path, config_file: Path | None, force: bool = False) -> Path:
    """Restore a backup into the data dir (and the config file, if the backup has one and a path is given).
    Returns the folder holding the replaced files. Nothing is changed if any step fails."""
    if not force and backend_running(settings):
        raise BackupError(
            f"the backend is running (port {settings.bind_port} answers): "
            "stop it (or the FCSBackend service) first"
        )
    with zipfile.ZipFile(backup) as z:
        info = read_manifest(z)
        known = _revisions()
        if info.schema_revision and info.schema_revision not in known:
            raise BackupError(
                f"backup database schema {info.schema_revision} is newer than this backend "
                f"({head_revision()}): install a newer backend first"
            )
        data_dir = settings.ensure_data_dir()
        targets = {DB_NAME: db_path(settings), JWT_SECRET_FILE: data_dir / JWT_SECRET_FILE}
        if config_file is not None:
            targets[CONFIG_NAME] = config_file
        targets = {n: t for n, t in targets.items() if n in info.files}
        old_files = [
            t.with_name(t.name + extra)
            for n, t in targets.items()
            for extra in (("", "-wal", "-shm") if n == DB_NAME else ("",))
        ]
        old_files = [f for f in old_files if f.exists()]
        keep = data_dir / f"pre-restore-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"
        keep.mkdir()
        moved: list[tuple[Path, Path]] = []
        try:
            for old in old_files:
                dest = keep / old.name
                shutil.move(str(old), dest)  # Windows: fails while a running backend keeps the database open
                moved.append((dest, old))
            for name, target in targets.items():
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(z.read(name))
        except OSError as exc:
            for dest, old in reversed(moved):
                shutil.move(str(dest), old)
            shutil.rmtree(keep, ignore_errors=True)
            raise BackupError(
                f"could not replace the files ({exc}); is the backend still running? Nothing changed."
            ) from exc
    return keep
