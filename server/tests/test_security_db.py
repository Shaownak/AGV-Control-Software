from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from fleet_api.models import Role

from fcs_server.config import load_settings
from fcs_server.db import Base, Database
from fcs_server.security import Principal, TokenError, TokenService, hash_password, verify_password


def test_password_hashing() -> None:
    h = hash_password("s3cret-pass")
    assert h != "s3cret-pass"
    assert verify_password(h, "s3cret-pass")
    assert not verify_password(h, "wrong")
    assert not verify_password("not-a-hash", "x")


def test_tokens() -> None:
    svc = TokenService("0123456789abcdef0123456789abcdef", expiry_s=60)
    tok = svc.issue(Principal("ana", Role.ENGINEER))
    assert svc.verify(tok) == Principal("ana", Role.ENGINEER)
    with pytest.raises(TokenError):
        svc.verify(tok + "x")
    with pytest.raises(TokenError):
        TokenService("another-secret-abcdef-0123456789abcdef", 60).verify(tok)
    expired = svc.issue(Principal("ana", Role.ENGINEER), now=1_000_000.0)
    with pytest.raises(TokenError):
        svc.verify(expired)
    with pytest.raises(ValueError):
        TokenService("short", 60)


def test_migrations_match_models(tmp_path: Path) -> None:
    db = Database(f"sqlite:///{(tmp_path / 't.db').as_posix()}")
    db.migrate()
    with db.engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == [], f"models and migrations differ: {diff}"
    db.migrate()  # idempotent
    db.dispose()


def test_jwt_secret_generated_once(tmp_path: Path) -> None:
    s = load_settings(tmp_path / "none.toml", data_dir=tmp_path)
    a = s.resolved_jwt_secret()
    assert len(a) >= 32 and a == s.resolved_jwt_secret()
    assert (tmp_path / "jwt_secret").exists()


def test_settings_from_toml_and_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "c.toml"
    cfg.write_text('bind_port = 9000\nzenoh_connect = ["tcp/10.0.0.5:7447"]\n')
    monkeypatch.setenv("FCS_TELEMETRY_HZ", "5")
    monkeypatch.setenv("FCS_ZENOH_LISTEN", "tcp/0.0.0.0:7448, tcp/0.0.0.0:7449")
    s = load_settings(cfg)
    assert s.bind_port == 9000 and s.zenoh_connect == ["tcp/10.0.0.5:7447"]
    assert s.telemetry_hz == 5.0 and s.zenoh_listen == ["tcp/0.0.0.0:7448", "tcp/0.0.0.0:7449"]
    with pytest.raises(ValueError):
        load_settings(cfg, stale_after_s=5, offline_timeout_s=3)
