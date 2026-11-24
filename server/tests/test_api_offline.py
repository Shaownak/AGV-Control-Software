"""REST, auth, roles and audit without any AGV connection."""

from fastapi.testclient import TestClient

from .conftest import ADMIN_PASSWORD, add_user, login


def test_health_and_auth_required(offline_client: TestClient) -> None:
    assert offline_client.get("/api/v1/health").json()["ok"] is True
    assert offline_client.get("/api/v1/agvs").status_code == 401
    assert offline_client.get("/api/v1/agvs", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_login_and_me(offline_client: TestClient) -> None:
    bad = offline_client.post("/api/v1/auth/login", json={"username": "admin", "password": "wrong"})
    assert bad.status_code == 401
    admin = login(offline_client, "admin", ADMIN_PASSWORD)
    me = offline_client.get("/api/v1/auth/me", headers=admin).json()
    assert me["username"] == "admin" and me["role"] == "admin"


def test_roles_on_user_management(offline_client: TestClient) -> None:
    admin = login(offline_client, "admin", ADMIN_PASSWORD)
    op = add_user(offline_client, admin, "olga", "operator")
    assert offline_client.get("/api/v1/users", headers=op).status_code == 403
    r = offline_client.post(
        "/api/v1/users",
        headers=admin,
        json={"username": "olga", "password": "password-123", "role": "operator"},
    )
    assert r.status_code == 409
    r = offline_client.post(
        "/api/v1/users", headers=admin, json={"username": "x", "password": "short", "role": "operator"}
    )
    assert r.status_code == 422


def test_disabled_user_token_rejected(offline_client: TestClient) -> None:
    admin = login(offline_client, "admin", ADMIN_PASSWORD)
    op = add_user(offline_client, admin, "olga", "operator")
    uid = next(
        u["id"] for u in offline_client.get("/api/v1/users", headers=admin).json() if u["username"] == "olga"
    )
    assert (
        offline_client.patch(f"/api/v1/users/{uid}", headers=admin, json={"active": False}).status_code == 200
    )
    assert offline_client.get("/api/v1/auth/me", headers=op).status_code == 401


def test_admin_cannot_lock_self_out(offline_client: TestClient) -> None:
    admin = login(offline_client, "admin", ADMIN_PASSWORD)
    me = offline_client.get("/api/v1/auth/me", headers=admin).json()
    assert (
        offline_client.patch(
            f"/api/v1/users/{me['id']}", headers=admin, json={"role": "operator"}
        ).status_code
        == 400
    )
    assert offline_client.delete(f"/api/v1/users/{me['id']}", headers=admin).status_code == 400


def test_change_password(offline_client: TestClient) -> None:
    admin = login(offline_client, "admin", ADMIN_PASSWORD)
    op = add_user(offline_client, admin, "olga", "operator")
    r = offline_client.post(
        "/api/v1/auth/password", headers=op, json={"old_password": "bad", "new_password": "newpass-123"}
    )
    assert r.status_code == 400
    r = offline_client.post(
        "/api/v1/auth/password",
        headers=op,
        json={"old_password": "password-123", "new_password": "newpass-123"},
    )
    assert r.status_code == 204
    login(offline_client, "olga", "newpass-123")


def test_commands_role_checked_and_audited(offline_client: TestClient) -> None:
    admin = login(offline_client, "admin", ADMIN_PASSWORD)
    op = add_user(offline_client, admin, "olga", "operator")
    r = offline_client.post("/api/v1/agvs/3/commands", headers=op, json={"command": "release_estop"})
    assert r.status_code == 403
    r = offline_client.post("/api/v1/agvs/3/commands", headers=op, json={"command": "pause"})
    assert r.status_code == 404  # unknown AGV
    r = offline_client.post("/api/v1/agvs/3/commands", headers=op, json={"command": "fly"})
    assert r.status_code == 422
    r = offline_client.post("/api/v1/agvs/3/commands", headers=op, json={"command": "acquire_control"})
    assert r.status_code == 400
    audit = offline_client.get("/api/v1/audit", headers=admin, params={"user": "olga"}).json()
    denied = [a for a in audit if a["action"] == "release_estop"]
    assert denied and denied[0]["ok"] is False and denied[0]["agv_id"] == 3
    actions = {a["action"] for a in offline_client.get("/api/v1/audit", headers=admin).json()}
    assert {"login", "create_user", "backend_start"} <= actions


def test_ws_rejects_bad_token(offline_client: TestClient) -> None:
    import pytest
    from starlette.websockets import WebSocketDisconnect

    with (
        pytest.raises(WebSocketDisconnect) as exc,
        offline_client.websocket_connect("/ws/telemetry?token=bad") as ws,
    ):
        ws.receive_json()
    assert exc.value.code == 4401
