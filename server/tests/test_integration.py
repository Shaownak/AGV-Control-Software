"""Backend against 3 in-process fake AGVs over real Zenoh (the P1.5 'runs against fake_agv' check)."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fake_agv import demo_site
from fake_agv.fleet import FakeFleet, FleetRates, ScheduledFault, build_fleet
from fake_agv.sim_agv import FaultKind
from fastapi.testclient import TestClient
from fleet_api.session import ZenohSettings

from fcs_server.app import create_app

from .conftest import ADMIN_PASSWORD, add_user, login, make_settings

PORT = 17_460
COUNT = 3
DROP_AGV = 3
DROP_AT_S = 6.0
DROP_FOR_S = 4.0


def wait_for(pred: Callable[[], bool], timeout: float = 8.0, step: float = 0.1) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(step)
    return pred()


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    tmp: Path = tmp_path_factory.mktemp("integration")
    graph = demo_site.demo_graph()
    missions = [demo_site.demo_mission(graph, i) for i in range(COUNT)]
    agvs = build_fleet(
        COUNT, graph, missions, demo_site.spawn_poses(graph, COUNT), time.time(), demo_site.ROOM
    )
    fleet = FakeFleet(
        agvs,
        ZenohSettings(listen=[f"tcp/127.0.0.1:{PORT}"], multicast_scouting=False),
        FleetRates(),
        [ScheduledFault(DROP_AGV, FaultKind.COMM_DROP, DROP_AT_S, DROP_FOR_S)],
    )
    fleet.start()
    app = create_app(make_settings(tmp, zenoh_connect=[f"tcp/127.0.0.1:{PORT}"]))
    with TestClient(app) as client:
        admin = login(client, "admin", ADMIN_PASSWORD)
        env = {
            "client": client,
            "fleet": fleet,
            "app": app,
            "admin": admin,
            "op": add_user(client, admin, "olga", "operator"),
            "eng": add_user(client, admin, "erik", "engineer"),
        }

        def all_idle() -> bool:
            views = client.get("/api/v1/agvs", headers=admin).json()
            return len(views) == COUNT and all(v["online"] and v["status"]["state"] == "IDLE" for v in views)

        assert wait_for(all_idle, 10.0), client.get("/api/v1/agvs", headers=admin).json()
        yield env
    fleet.stop()


def agv(env: dict[str, Any], agv_id: int) -> dict[str, Any]:
    r = env["client"].get(f"/api/v1/agvs/{agv_id}", headers=env["admin"])
    assert r.status_code == 200
    data: dict[str, Any] = r.json()
    return data


def cmd(env: dict[str, Any], who: str, agv_id: int, command: str, **params: Any) -> Any:
    return env["client"].post(
        f"/api/v1/agvs/{agv_id}/commands", headers=env[who], json={"command": command, "params": params}
    )


def test_registry_lists_fleet(env: dict[str, Any]) -> None:
    views = env["client"].get("/api/v1/agvs", headers=env["op"]).json()
    assert [v["agv_id"] for v in views] == [1, 2, 3]
    assert views[0]["info"]["simulated"] is True and views[0]["name"] == "AGV-01"


def test_soft_estop_latches_and_release_needs_engineer(env: dict[str, Any]) -> None:
    r = cmd(env, "op", 1, "start_mission", mission_id="demo_loop_1")
    assert r.status_code == 200 and r.json()["ok"], r.text
    r = cmd(env, "op", 1, "soft_estop")
    assert r.json()["ok"] and r.json()["state"] == "ESTOP"
    assert cmd(env, "op", 1, "resume").json()["ok"] is False
    assert cmd(env, "op", 1, "release_estop").status_code == 403
    r = cmd(env, "eng", 1, "release_estop")
    assert r.json()["ok"] and r.json()["state"] == "IDLE"
    released_at = r.json()["stamp"]
    # Statuses arrive at 10 Hz: wait for one published after the release, then check it.
    assert wait_for(lambda: agv(env, 1)["status"]["stamp"] > released_at + 0.15)
    after = agv(env, 1)["status"]
    assert after["state"] == "IDLE" and after["motion_enabled"] is False  # never auto-resumes
    time.sleep(0.5)
    assert agv(env, 1)["status"]["state"] == "IDLE"
    assert cmd(env, "op", 1, "enable_motion").json()["ok"]


def test_speed_limit_clamped(env: dict[str, Any]) -> None:
    r = cmd(env, "op", 2, "set_speed_limit", speed_limit_m_s=9.0)
    assert r.json()["ok"] and r.json()["data"]["applied_m_s"] == 0.5
    assert wait_for(lambda: agv(env, 2)["status"]["speed_limit_m_s"] == 0.5)


def test_audit_has_commands_and_agv_state_changes(env: dict[str, Any]) -> None:
    client, admin = env["client"], env["admin"]
    app = env["app"]
    app.state.fcs.store.flush()
    audit = client.get("/api/v1/audit", headers=admin, params={"agv_id": 1, "limit": 500}).json()
    actions = [(a["action"], a["user"]) for a in audit]
    assert ("soft_estop", "olga") in actions
    assert ("release_estop", "erik") in actions
    assert ("release_estop", "olga") in actions  # the denied attempt is audited too
    states = [a for a in audit if a["action"] == "agv_state"]
    assert any(a["params"].get("new") == "ESTOP" and a["user"] == "olga" for a in states)


def test_alarms_recorded_and_acked(env: dict[str, Any]) -> None:
    client, op = env["client"], env["op"]
    env["app"].state.fcs.store.flush()
    alarms = client.get("/api/v1/alarms", headers=op, params={"agv_id": 1}).json()
    soft = [a for a in alarms if a["code"] == "ESTOP-SOFT"]
    assert soft and soft[0]["active"] is False  # raised by the E-stop, cleared by the release
    r = client.post(f"/api/v1/alarms/{soft[0]['id']}/ack", headers=op)
    assert r.status_code == 200 and r.json()["acked_by"] == "olga"


def test_telemetry_websocket(env: dict[str, Any]) -> None:
    client = env["client"]
    token = env["op"]["Authorization"].split()[1]
    with client.websocket_connect(f"/ws/telemetry?token={token}") as ws:
        snap = ws.receive_json()
        assert snap["type"] == "snapshot" and len(snap["agvs"]) == COUNT
        assert snap["config"]["role"] == "operator"
        ws.send_json({"type": "subscribe", "streams": ["scan:2", "path:*"]})
        seen: dict[str, set[int]] = {}
        deadline = time.time() + 5.0
        while time.time() < deadline and not (
            {1, 2, 3} <= seen.get("status", set()) and seen.get("scan") and seen.get("path")
        ):  # path is 1 Hz
            m = ws.receive_json()
            if "agv_id" in m:
                seen.setdefault(m["type"], set()).add(m["agv_id"])
        assert {1, 2, 3} <= seen["status"]
        assert seen.get("scan") == {2}  # only the subscribed AGV
        assert seen.get("path")


def test_manual_drive_with_control_lock(env: dict[str, Any]) -> None:
    client, op, eng = env["client"], env["op"], env["eng"]
    r = client.post("/api/v1/agvs/2/control", headers=op)
    assert r.status_code == 200, r.text
    session = r.json()["session_id"]
    assert client.post("/api/v1/agvs/2/control", headers=eng).status_code == 409  # exclusive
    assert wait_for(lambda: agv(env, 2)["status"]["state"] == "MANUAL")
    token = op["Authorization"].split()[1]
    eng_token = eng["Authorization"].split()[1]
    from starlette.websockets import WebSocketDisconnect

    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(f"/ws/teleop/2?token={eng_token}&session={session}") as bad,
    ):
        bad.receive_json()
    x0 = agv(env, 2)["status"]["pose"]["x"]
    with client.websocket_connect(f"/ws/teleop/2?token={token}&session={session}") as ws:
        for _ in range(40):  # 2 s at 20 Hz, asking for more than the manual limit
            ws.send_json({"vx": 2.0, "vy": 0.0, "wz": 0.0, "deadman": True})
            time.sleep(0.05)
        moving = agv(env, 2)["status"]
        assert moving["velocity"]["vx"] > 0.1
        assert (moving["velocity"]["vx"] ** 2 + moving["velocity"]["vy"] ** 2) ** 0.5 <= 0.3 + 1e-6
    # socket closed: the dead-man stops the AGV
    assert wait_for(lambda: abs(agv(env, 2)["status"]["velocity"]["vx"]) < 1e-3, 3.0)
    assert agv(env, 2)["status"]["pose"]["x"] > x0 + 0.2
    assert client.delete("/api/v1/agvs/2/control", headers=eng).status_code == 403
    assert client.delete("/api/v1/agvs/2/control", headers=op).status_code == 204
    assert wait_for(lambda: agv(env, 2)["status"]["state"] == "IDLE")


def test_offline_detection_and_return(env: dict[str, Any]) -> None:
    assert wait_for(lambda: not agv(env, DROP_AGV)["online"], DROP_AT_S + 6.0)
    assert agv(env, DROP_AGV)["stale"] is True
    assert wait_for(lambda: agv(env, DROP_AGV)["online"], DROP_FOR_S + 6.0)
    env["app"].state.fcs.store.flush()
    events = (
        env["client"]
        .get("/api/v1/events", headers=env["op"], params={"agv_id": DROP_AGV, "kind": "link"})
        .json()
    )
    assert [e["message"] for e in events][:2] == ["online", "offline"]


def test_stop_all(env: dict[str, Any]) -> None:
    r = env["client"].post("/api/v1/fleet/stop-all", headers=env["op"], json={"reason": "test"})
    assert r.status_code == 200
    results = r.json()["results"]
    assert set(results) == {"1", "2", "3"}
    assert wait_for(lambda: all(agv(env, i)["status"]["state"] == "ESTOP" for i in (1, 2, 3)), 5.0)


def test_video_request_relayed_and_audited(env: dict[str, Any]) -> None:
    client, op, admin = env["client"], env["op"], env["admin"]
    r = client.post("/api/v1/agvs/3/video", headers=op, json={"camera": "front", "action": "start"})
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is False and "no video" in r.json()["message"]  # fake_agv has no cameras
    keep = client.post("/api/v1/agvs/3/video", headers=op, json={"camera": "front", "action": "keepalive"})
    assert keep.status_code == 200
    assert (
        client.post(
            "/api/v1/agvs/99/video", headers=op, json={"camera": "front", "action": "start"}
        ).status_code
        == 404
    )
    bad = client.post("/api/v1/agvs/3/video", headers=op, json={"camera": "../x", "action": "start"})
    assert bad.status_code == 422
    env["app"].state.fcs.store.flush()
    audit = client.get("/api/v1/audit", headers=admin, params={"agv_id": 3, "limit": 500}).json()
    actions = [a["action"] for a in audit]
    assert "video_start" in actions and "video_keepalive" not in actions  # keepalives are not audited
