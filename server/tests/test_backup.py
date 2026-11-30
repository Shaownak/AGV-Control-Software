"""P4.3 backup and restore: download (admin, audited), CLI backup + restore, checks that refuse damaged or too new
backups and a running backend."""

from __future__ import annotations

import io
import json
import socket
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from fcs_server import backup
from fcs_server.__main__ import main
from fcs_server.app import create_app

from .conftest import ADMIN_PASSWORD, add_user, login, make_settings


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def users_in(db: Path) -> list[str]:
    eng = create_engine(f"sqlite:///{db.as_posix()}")
    with eng.connect() as c:
        names = [r[0] for r in c.execute(text("SELECT username FROM users ORDER BY username"))]
    eng.dispose()
    return names


def test_download_is_admin_only_and_audited(offline_client: TestClient) -> None:
    admin = login(offline_client, "admin", ADMIN_PASSWORD)
    op = add_user(offline_client, admin, "olga", "operator")
    assert offline_client.get("/api/v1/admin/backup", headers=op).status_code == 403
    r = offline_client.get("/api/v1/admin/backup", headers=admin)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert "fcs_backup_" in r.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        info = backup.read_manifest(z)
        assert "fcs.db" in info.files and info.schema_revision == backup.head_revision()
    audit = offline_client.get("/api/v1/audit", headers=admin).json()
    assert any(a["action"] == "backup_download" for a in audit)


def test_cli_backup_and_restore_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    port = free_port()
    src = tmp_path / "pc1"
    settings = make_settings(src, bind_port=port)
    with TestClient(create_app(settings, connect_fleet=False)) as client:
        add_user(client, login(client, "admin", ADMIN_PASSWORD), "erik", "engineer")
    (src / "jwt_secret").write_text("kept-in-data-dir", encoding="utf-8")  # a secret generated on first start
    cfg = src / "fcs_server.toml"
    cfg.write_text(f'data_dir = "{(tmp_path / "pc2").as_posix()}"\nbind_port = {port}\n', encoding="utf-8")
    monkeypatch.setenv("FCS_DATA_DIR", src.as_posix())
    monkeypatch.setenv("FCS_BIND_PORT", str(port))
    out = tmp_path / "backups"
    out.mkdir()
    assert main(["backup", "--config", str(cfg), "--out", str(out)]) == 0
    (zip_file,) = out.glob("fcs_backup_*.zip")

    # Restore onto a second PC: its own (empty) database is kept aside, the backup's comes in.
    dst = tmp_path / "pc2"
    with TestClient(create_app(make_settings(dst, bind_port=port), connect_fleet=False)):
        pass
    assert users_in(dst / "fcs.db") == ["admin"]
    monkeypatch.setenv("FCS_DATA_DIR", dst.as_posix())
    cfg2 = tmp_path / "pc2.toml"
    assert main(["restore", str(zip_file), "--config", str(cfg2)]) == 0
    assert users_in(dst / "fcs.db") == ["admin", "erik"]
    assert (dst / "jwt_secret").read_bytes() == (src / "jwt_secret").read_bytes()
    assert cfg2.read_text(encoding="utf-8") == cfg.read_text(encoding="utf-8")
    (kept,) = dst.glob("pre-restore-*")
    assert (kept / "fcs.db").exists()
    with TestClient(create_app(make_settings(dst, bind_port=port), connect_fleet=False)) as client:
        assert login(client, "admin", ADMIN_PASSWORD)  # the restored database starts and migrates


def test_restore_refuses_damage_newer_schema_and_running_backend(tmp_path: Path) -> None:
    port = free_port()
    settings = make_settings(tmp_path / "pc", bind_port=port)
    with TestClient(create_app(settings, connect_fleet=False)):
        pass
    data, _ = backup.create_bytes(settings, None, "test")

    def rewrite(edit_manifest: bool, flip_db: bool) -> Path:
        src = zipfile.ZipFile(io.BytesIO(data))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for name in src.namelist():
                raw = src.read(name)
                if name == backup.MANIFEST and edit_manifest:
                    m = json.loads(raw)
                    m["schema_revision"] = "9999"
                    raw = json.dumps(m).encode()
                if name == backup.DB_NAME and flip_db:
                    raw = raw[:-1] + bytes([raw[-1] ^ 1])
                z.writestr(name, raw)
        path = tmp_path / f"b_{edit_manifest}_{flip_db}.zip"
        path.write_bytes(buf.getvalue())
        return path

    with pytest.raises(backup.BackupError, match="checksum"):
        backup.restore(settings, rewrite(False, True), None)
    with pytest.raises(backup.BackupError, match="newer"):
        backup.restore(settings, rewrite(True, False), None)
    with socket.socket() as srv:  # something answers on the backend port: refused
        srv.bind(("127.0.0.1", port))
        srv.listen()
        with pytest.raises(backup.BackupError, match="running"):
            backup.restore(settings, rewrite(False, False), None)
    bad = tmp_path / "not_a_backup.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("x.txt", "x")
    with pytest.raises(backup.BackupError, match="manifest"):
        backup.restore(settings, bad, None)


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="open files block moves only on Windows")
def test_restore_rolls_back_when_the_database_is_open(tmp_path: Path) -> None:
    import sqlite3

    settings = make_settings(tmp_path / "pc", bind_port=free_port())
    with TestClient(create_app(settings, connect_fleet=False)):
        pass
    data, _ = backup.create_bytes(settings, None, "test")
    zip_file = tmp_path / "b.zip"
    zip_file.write_bytes(data)
    (tmp_path / "pc" / "jwt_secret").write_text("old", encoding="utf-8")
    con = sqlite3.connect(tmp_path / "pc" / "fcs.db")  # a backend on another port still has it open
    try:
        with pytest.raises(backup.BackupError, match="Nothing changed"):
            backup.restore(settings, zip_file, None)
    finally:
        con.close()
    assert (tmp_path / "pc" / "jwt_secret").read_text(encoding="utf-8") == "old"
    assert not list((tmp_path / "pc").glob("pre-restore-*"))
