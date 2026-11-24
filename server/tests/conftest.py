from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fcs_server.app import create_app
from fcs_server.config import Settings, load_settings

ADMIN_PASSWORD = "admin-pass-123"


def make_settings(tmp_path: Path, **kw: Any) -> Settings:
    base: dict[str, Any] = {
        "data_dir": tmp_path,
        "jwt_secret": "test-secret-0123456789abcdef-0123456789",
        "initial_admin_password": ADMIN_PASSWORD,
    }
    base.update(kw)
    return load_settings(tmp_path / "missing.toml", **base)


def login(client: TestClient, username: str, password: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def add_user(
    client: TestClient, admin: dict[str, str], username: str, role: str, password: str = "password-123"
) -> dict[str, str]:
    r = client.post(
        "/api/v1/users", headers=admin, json={"username": username, "password": password, "role": role}
    )
    assert r.status_code == 201, r.text
    return login(client, username, password)


@pytest.fixture
def offline_client(tmp_path: Path) -> Iterator[TestClient]:
    """Backend without a Zenoh connection (REST/auth/DB tests)."""
    app = create_app(make_settings(tmp_path), connect_fleet=False)
    with TestClient(app) as client:
        yield client
