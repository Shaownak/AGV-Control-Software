"""Backend settings: defaults < TOML file < environment variables (FCS_*).

The config file path comes from `FCS_CONFIG` (default `fcs_server.toml` in the working directory).
Secrets (JWT key, initial admin password) are generated on first start and stored in the data
directory, never committed. See server/config/fcs_server.example.toml.
"""

from __future__ import annotations

import os
import secrets
import tomllib
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator

ENV_PREFIX = "FCS_"
DEFAULT_CONFIG = "fcs_server.toml"
JWT_SECRET_FILE = "jwt_secret"
JWT_SECRET_BYTES = 32


class Settings(BaseModel):
    # HTTP
    bind_host: str = "127.0.0.1"  # set 0.0.0.0 for LAN browser access (Settings toggle)
    bind_port: int = Field(default=8470, ge=1, le=65535)
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:1420", "http://127.0.0.1:1420", "tauri://localhost"]
    )

    # Storage
    data_dir: Path = Path("data")
    database_file: str = "fcs.db"

    # Auth
    jwt_secret: str = ""  # empty = generate and keep in data_dir/jwt_secret
    jwt_expiry_s: int = Field(default=12 * 3600, ge=60)
    initial_admin_user: str = "admin"
    initial_admin_password: str = ""  # empty = generate and write to data_dir/initial_admin_password.txt

    # Fleet API (Zenoh)
    zenoh_mode: str = "peer"
    zenoh_connect: list[str] = Field(default_factory=lambda: ["tcp/127.0.0.1:7447"])
    zenoh_listen: list[str] = Field(default_factory=list)
    zenoh_multicast_scouting: bool = False
    command_timeout_s: float = Field(default=2.0, gt=0, le=30)
    config_timeout_s: float = Field(default=30.0, gt=0, le=300)

    # Telemetry / liveness
    telemetry_hz: float = Field(default=10.0, gt=0, le=50)
    stale_after_s: float = Field(default=1.0, gt=0)  # status older than this is shown as stale
    offline_timeout_s: float = Field(default=3.0, gt=0)  # no status for this long = OFFLINE
    ws_event_queue: int = Field(default=1000, ge=10)  # per WebSocket client, oldest dropped first
    pc_heartbeat_hz: float = Field(default=1.0, gt=0, le=10)
    # Manual control: a control lock with no open drive socket for this long (app closed, reloaded or crashed
    # without releasing) is released, so the AGV returns to IDLE and can be taken again (rule 5 still holds).
    control_idle_release_s: float = Field(default=10.0, gt=0, le=300)

    # AGV journal upload and sync (P4.2)
    journal_sync_s: float = Field(
        default=5.0, gt=0, le=600
    )  # how often online AGVs are asked for new records
    journal_chunk_records: int = Field(default=2000, ge=1, le=5000)  # records per query
    journal_max_chunks: int = Field(default=20, ge=1)  # per AGV and round (catch-up continues next round)
    journal_retention_days: float = Field(
        default=30.0, gt=0
    )  # uploaded track points and AGV logs kept this long

    @field_validator("zenoh_mode")
    @classmethod
    def _mode(cls, v: str) -> str:
        if v not in ("peer", "client"):
            raise ValueError("zenoh_mode must be 'peer' or 'client'")
        return v

    @property
    def database_url(self) -> str:
        return f"sqlite:///{(self.data_dir / self.database_file).as_posix()}"

    def ensure_data_dir(self) -> Path:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        return self.data_dir

    def resolved_jwt_secret(self) -> str:
        """Configured secret, else the one stored in the data dir (created on first use)."""
        if self.jwt_secret:
            return self.jwt_secret
        path = self.ensure_data_dir() / JWT_SECRET_FILE
        if path.exists():
            return path.read_text(encoding="utf-8").strip()
        value = secrets.token_urlsafe(JWT_SECRET_BYTES)
        path.write_text(value, encoding="utf-8")
        return value


def _env_overrides(fields: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name in fields:
        raw = os.environ.get(ENV_PREFIX + name.upper())
        if raw is None:
            continue
        if fields[name].annotation in (list[str],):
            out[name] = [p.strip() for p in raw.split(",") if p.strip()]
        else:
            out[name] = raw
    return out


def config_path(path: Path | None = None) -> Path:
    """The config file used: the given path, else $FCS_CONFIG, else fcs_server.toml in the working dir."""
    return path or Path(os.environ.get(ENV_PREFIX + "CONFIG", DEFAULT_CONFIG))


def load_settings(path: Path | None = None, **overrides: Any) -> Settings:
    cfg_path = config_path(path)
    data: dict[str, Any] = {}
    if cfg_path.exists():
        with cfg_path.open("rb") as f:
            data = tomllib.load(f)
    data.update(_env_overrides(Settings.model_fields))
    data.update(overrides)
    settings = Settings.model_validate(data)
    if settings.offline_timeout_s <= settings.stale_after_s:
        raise ValueError("offline_timeout_s must be greater than stale_after_s")
    return settings
