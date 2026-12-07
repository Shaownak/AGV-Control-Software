"""Manual-control lock against in-process fake AGVs: one controller per AGV (safety rule 5), and a session left
on the AGV by an app that closed, reloaded or crashed while driving never locks the AGV for good."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fake_agv import demo_site
from fake_agv.fleet import FakeFleet, FleetRates, build_fleet
from fastapi.testclient import TestClient
from fleet_api.session import ZenohSettings

from fcs_server.app import create_app
from fcs_server.state import AppState

from .conftest import ADMIN_PASSWORD, add_user, login, make_settings
from .test_integration import wait_for

PORT = 17_470
COUNT = 2
IDLE_RELEASE_S = 1.0  # short idle limit so the auto-release test stays quick


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    tmp: Path = tmp_path_factory.mktemp("control")
    graph = demo_site.demo_graph()
    missions = [demo_site.demo_mission(graph, i) for i in range(COUNT)]
    agvs = build_fleet(
        COUNT, graph, missions, demo_site.spawn_poses(graph, COUNT), time.time(), demo_site.ROOM
    )
    fleet = FakeFleet(
        agvs, ZenohSettings(listen=[f"tcp/127.0.0.1:{PORT}"], multicast_scouting=False), FleetRates(), []
    )
    fleet.start()
    app = create_app(
        make_settings(tmp, zenoh_connect=[f"tcp/127.0.0.1:{PORT}"], control_idle_release_s=IDLE_RELEASE_S)
    )
    with TestClient(app) as client:
        admin = login(client, "admin", ADMIN_PASSWORD)
        e = {
            "client": client,
            "app": app,
            "admin": admin,
            "op": add_user(client, admin, "olga", "operator"),
            "eng": add_user(client, admin, "erik", "engineer"),
        }

        def all_idle() -> bool:
            views = client.get("/api/v1/agvs", headers=admin).json()
            return len(views) == COUNT and all(v["online"] and v["status"]["state"] == "IDLE" for v in views)

        assert wait_for(all_idle, 10.0)
        yield e
    fleet.stop()


def status(env: dict[str, Any], agv_id: int) -> dict[str, Any]:
    r = env["client"].get(f"/api/v1/agvs/{agv_id}", headers=env["admin"])
    assert r.status_code == 200
    data: dict[str, Any] = r.json()["status"]
    return data


def take(env: dict[str, Any], who: str, agv_id: int) -> Any:
    return env["client"].post(f"/api/v1/agvs/{agv_id}/control", headers=env[who])


def token(env: dict[str, Any], who: str) -> str:
    return str(env[who]["Authorization"].split()[1])


def state(env: dict[str, Any]) -> AppState:
    st: AppState = env["app"].state.fcs
    return st


def test_open_drive_socket_keeps_control_exclusive(env: dict[str, Any]) -> None:
    r = take(env, "op", 1)
    assert r.status_code == 200, r.text
    session = r.json()["session_id"]
    with env["client"].websocket_connect(f"/ws/teleop/1?token={token(env, 'op')}&session={session}") as ws:
        ws.send_json({"vx": 0.0, "vy": 0.0, "wz": 0.0, "deadman": False})
        assert wait_for(lambda: state(env).control.is_live(1), 2.0)
        other = take(env, "eng", 1)
        assert other.status_code == 409 and "olga" in other.json()["detail"]
        twice = take(env, "op", 1)  # the same user in a second window
        assert twice.status_code == 409 and "another window" in twice.json()["detail"]
        assert wait_for(lambda: status(env, 1)["control_session"] == session)
    assert env["client"].delete("/api/v1/agvs/1/control", headers=env["op"]).status_code == 204
    assert wait_for(lambda: status(env, 1)["state"] == "IDLE")


def test_lock_counts_before_the_agv_status_shows_it(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Statuses arrive at 10 Hz: right after a take, the last one still shows the AGV without a controller."""
    before = state(env).registry.view(2)
    first = take(env, "op", 2)
    assert first.status_code == 200, first.text
    with monkeypatch.context() as m:
        m.setattr(state(env).registry, "view", lambda _agv_id: before)
        other = take(env, "eng", 2)
        assert other.status_code == 409 and "olga" in other.json()["detail"]
        again = take(env, "op", 2)  # the app reloaded at once: same user, no drive socket
        assert again.status_code == 200, again.text
    assert wait_for(lambda: status(env, 2)["control_session"] == again.json()["session_id"])
    assert env["client"].delete("/api/v1/agvs/2/control", headers=env["op"]).status_code == 204
    assert wait_for(lambda: status(env, 2)["state"] == "IDLE")


def test_same_user_retakes_after_unclean_exit(env: dict[str, Any]) -> None:
    first = take(env, "op", 1).json()["session_id"]
    with env["client"].websocket_connect(f"/ws/teleop/1?token={token(env, 'op')}&session={first}") as ws:
        ws.send_json({"vx": 0.1, "vy": 0.0, "wz": 0.0, "deadman": True})
    # app closed without releasing: the AGV still holds the dead session; another user must wait
    assert wait_for(lambda: status(env, 1)["control_session"] == first)
    assert take(env, "eng", 1).status_code == 409
    again = take(env, "op", 1)
    assert again.status_code == 200, again.text
    second = again.json()["session_id"]
    assert second != first
    assert wait_for(lambda: status(env, 1)["control_session"] == second)
    assert status(env, 1)["state"] == "MANUAL"
    state(env).store.flush()
    audit = env["client"].get("/api/v1/audit", headers=env["admin"], params={"agv_id": 1}).json()
    assert any(a["action"] == "control_takeover" and a["user"] == "olga" for a in audit)
    assert env["client"].delete("/api/v1/agvs/1/control", headers=env["op"]).status_code == 204
    assert wait_for(lambda: status(env, 1)["state"] == "IDLE")


def test_session_unknown_to_backend_is_released(env: dict[str, Any]) -> None:
    """E.g. the backend restarted while someone was driving: no lock here, but the AGV still holds the session."""
    old = take(env, "op", 2).json()["session_id"]
    assert wait_for(lambda: status(env, 2)["control_session"] == old)
    assert state(env).control.clear(2)
    r = take(env, "eng", 2)
    assert r.status_code == 200, r.text
    assert wait_for(lambda: status(env, 2)["control_session"] == r.json()["session_id"])
    assert env["client"].delete("/api/v1/agvs/2/control", headers=env["eng"]).status_code == 204
    assert wait_for(lambda: status(env, 2)["state"] == "IDLE")


def test_abandoned_lock_is_released_and_agv_leaves_manual(env: dict[str, Any]) -> None:
    session = take(env, "op", 1).json()["session_id"]
    with env["client"].websocket_connect(f"/ws/teleop/1?token={token(env, 'op')}&session={session}") as ws:
        ws.send_json({"vx": 0.0, "vy": 0.0, "wz": 0.0, "deadman": False})
    assert wait_for(lambda: status(env, 1)["state"] == "IDLE", IDLE_RELEASE_S + 5.0)
    assert wait_for(lambda: state(env).control.holder(1) is None, 2.0)
    state(env).store.flush()
    audit = env["client"].get("/api/v1/audit", headers=env["admin"], params={"agv_id": 1}).json()
    assert any(a["action"] == "control_auto_release" for a in audit)
    # another user may take it now
    r = take(env, "eng", 1)
    assert r.status_code == 200, r.text
    assert env["client"].delete("/api/v1/agvs/1/control", headers=env["eng"]).status_code == 204
