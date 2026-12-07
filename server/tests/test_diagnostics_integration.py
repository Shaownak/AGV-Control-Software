"""Diagnostics v1 against fake AGVs over real Zenoh: fault library, health, logs, export, self-test."""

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

PORT = 17_480
COUNT = 2


def wait_for(pred: Callable[[], bool], timeout: float = 8.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.1)
    return pred()


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    tmp: Path = tmp_path_factory.mktemp("diag")
    graph = demo_site.demo_graph()
    agvs = build_fleet(COUNT, graph, [], demo_site.spawn_poses(graph, COUNT), time.time(), demo_site.ROOM)
    fleet = FakeFleet(
        agvs,
        ZenohSettings(listen=[f"tcp/127.0.0.1:{PORT}"], multicast_scouting=False),
        FleetRates(),
        [ScheduledFault(2, FaultKind.BUMPER, 1.0)],
    )
    fleet.start()
    app = create_app(make_settings(tmp, zenoh_connect=[f"tcp/127.0.0.1:{PORT}"]))
    with TestClient(app) as client:
        admin = login(client, "admin", ADMIN_PASSWORD)
        e = {
            "client": client,
            "app": app,
            "admin": admin,
            "op": add_user(client, admin, "olga", "operator"),
            "eng": add_user(client, admin, "erik", "engineer"),
        }

        def ready() -> bool:
            d = client.get("/api/v1/agvs/2/diagnostics", headers=admin)
            return (
                d.status_code == 200
                and any(f["code"] == "BUMPER" and f["source"] == "alarm" for f in d.json()["faults"])
                and d.json()["health"]
            )

        # A backend that connects after the alarm was sent gets it with the next repeat (alarm_repeat_s = 10 s).
        assert wait_for(ready, 30.0)
        yield e
    fleet.stop()


def test_fault_library(env: dict[str, Any]) -> None:
    lib = env["client"].get("/api/v1/faults", headers=env["op"]).json()
    by_code = {f["code"]: f for f in lib}
    assert by_code["HEARTBEAT-LOST"]["mega_bit"] == 4 and by_code["HEARTBEAT-LOST"]["stops_motion"]
    assert by_code["BUMPER"]["fix"]


def test_diagnostics_of_faulty_agv(env: dict[str, Any]) -> None:
    d = env["client"].get("/api/v1/agvs/2/diagnostics", headers=env["op"]).json()
    bumper = next(f for f in d["faults"] if f["code"] == "BUMPER")
    assert bumper["source"] == "alarm" and bumper["info"]["category"] == "safety"
    assert d["fault_bits"] == 1 << 2  # Arduino BUMPER bit
    checks = {c["name"]: c["level"] for c in d["health"]["checks"]}
    assert checks["bumpers"] == "error" and checks["lidar"] == "ok"
    assert d["health_age_s"] < 3
    assert d["alarms"][0]["suggested_fix"]


def test_diagnostics_of_healthy_agv_and_unknown(env: dict[str, Any]) -> None:
    d = env["client"].get("/api/v1/agvs/1/diagnostics", headers=env["op"]).json()
    assert d["online"] and d["faults"] == [] and d["fault_bits"] == 0
    assert env["client"].get("/api/v1/agvs/9/diagnostics", headers=env["op"]).status_code == 404


def test_logs_query_and_level_filter(env: dict[str, Any]) -> None:
    c, op = env["client"], env["op"]
    logs = c.get("/api/v1/logs/2", headers=op, params={"since": 0, "min_level": "info"}).json()
    messages = [r["message"] for r in logs["records"]]
    assert "booting" in messages
    assert any("BUMPER" in m for m in messages)
    stamps = [r["stamp"] for r in logs["records"]]
    assert stamps == sorted(stamps)
    errors = c.get("/api/v1/logs/2", headers=op, params={"since": 0, "min_level": "error"}).json()["records"]
    assert errors and all(r["level"] in ("error", "critical") for r in errors)
    assert c.get("/api/v1/logs/9", headers=op).status_code == 404


def test_log_export_is_a_text_file_and_audited(env: dict[str, Any]) -> None:
    c = env["client"]
    r = c.get("/api/v1/logs/2/export", headers=env["op"], params={"since": 0})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    assert 'filename="agv_02_logs_' in r.headers["content-disposition"]
    lines = r.text.strip().splitlines()
    assert lines[0].startswith("# FCS log export AGV 2") and len(lines) > 2
    assert "Z " in lines[1]  # UTC ISO timestamp
    env["app"].state.fcs.store.flush()
    audit = c.get("/api/v1/audit", headers=env["admin"], params={"action": "export_logs"}).json()
    assert audit and audit[0]["user"] == "olga"


def test_self_test_needs_engineer_and_returns_report(env: dict[str, Any]) -> None:
    c = env["client"]
    r = c.post("/api/v1/agvs/1/commands", headers=env["op"], json={"command": "self_test"})
    assert r.status_code == 403
    r = c.post("/api/v1/agvs/1/commands", headers=env["eng"], json={"command": "self_test"})
    assert r.status_code == 200 and r.json()["ok"]
    assert {ch["name"] for ch in r.json()["data"]["report"]["checks"]} >= {"lidar", "arduino_link", "battery"}
