"""Roles across the whole API (docs/backend_api.md §1): every route is classified here, the classification matches
its dependencies, and lower roles really get 403. A new route fails this test until it is added to POLICY."""

from __future__ import annotations

import re
from typing import Any

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from fleet_api.models import COMMAND_MIN_ROLE, CommandName, Role

from fcs_server.api import agvs, diagnostics, plans, records, tuning, users

from .conftest import ADMIN_PASSWORD, add_user, login

MODULES = (users, agvs, records, plans, diagnostics, tuning)

POLICY: dict[tuple[str, str], str] = {
    ("POST", "/auth/login"): "public",
    ("GET", "/auth/me"): "operator",
    ("POST", "/auth/password"): "operator",
    ("GET", "/users"): "admin",
    ("POST", "/users"): "admin",
    ("PATCH", "/users/{user_id}"): "admin",
    ("DELETE", "/users/{user_id}"): "admin",
    ("GET", "/agvs"): "operator",
    ("GET", "/agvs/{agv_id}"): "operator",
    ("PATCH", "/agvs/{agv_id}"): "admin",
    ("DELETE", "/agvs/{agv_id}"): "admin",
    ("POST", "/agvs/{agv_id}/commands"): "operator",  # then per command: COMMAND_MIN_ROLE
    ("POST", "/agvs/{agv_id}/video"): "operator",
    ("POST", "/agvs/{agv_id}/control"): "operator",
    ("DELETE", "/agvs/{agv_id}/control"): "operator",
    ("POST", "/fleet/stop-all"): "operator",
    ("GET", "/alarms"): "operator",
    ("POST", "/alarms/{alarm_id}/ack"): "operator",
    ("GET", "/audit"): "operator",
    ("GET", "/events"): "operator",
    ("GET", "/maps"): "operator",
    ("GET", "/maps/{map_id}"): "operator",
    ("GET", "/maps/{map_id}/versions"): "operator",
    ("GET", "/maps/{map_id}/image"): "operator",
    ("POST", "/maps/import"): "engineer",
    ("DELETE", "/maps/{map_id}"): "engineer",
    ("POST", "/maps/{map_id}/publish"): "engineer",
    ("POST", "/agvs/{agv_id}/mapping/start"): "engineer",
    ("POST", "/agvs/{agv_id}/mapping/stop"): "engineer",
    ("GET", "/agvs/{agv_id}/live-map"): "operator",
    ("GET", "/route-graphs"): "operator",
    ("GET", "/route-graphs/{doc_id}"): "operator",
    ("GET", "/route-graphs/{doc_id}/versions"): "operator",
    ("POST", "/route-graphs/validate"): "operator",
    ("PUT", "/route-graphs/{doc_id}"): "engineer",
    ("DELETE", "/route-graphs/{doc_id}"): "engineer",
    ("POST", "/route-graphs/{doc_id}/publish"): "engineer",
    ("GET", "/missions"): "operator",
    ("GET", "/missions/{doc_id}"): "operator",
    ("GET", "/missions/{doc_id}/versions"): "operator",
    ("POST", "/missions/validate"): "operator",
    ("PUT", "/missions/{doc_id}"): "engineer",
    ("DELETE", "/missions/{doc_id}"): "engineer",
    ("POST", "/missions/{doc_id}/publish"): "engineer",
    ("GET", "/agvs/{agv_id}/config/{kind}"): "operator",
    ("POST", "/agvs/{agv_id}/goal"): "operator",
    ("GET", "/fleet/roster"): "operator",
    ("PUT", "/fleet/roster"): "engineer",
    ("GET", "/fleet/detection-rules"): "operator",
    ("PUT", "/fleet/detection-rules"): "engineer",
    ("GET", "/faults"): "operator",
    ("GET", "/agvs/{agv_id}/diagnostics"): "operator",
    ("GET", "/logs/{agv_id}"): "operator",
    ("GET", "/logs/{agv_id}/export"): "operator",
    ("GET", "/params/catalog"): "operator",
    ("GET", "/agvs/{agv_id}/params"): "operator",
    ("GET", "/agvs/{agv_id}/params/versions"): "operator",
    ("PUT", "/agvs/{agv_id}/params"): "engineer",
    ("POST", "/agvs/{agv_id}/params/rollback"): "engineer",
    ("POST", "/agvs/{agv_id}/calibration"): "engineer",
}

# Commands an operator may not send (docs/backend_api.md §1 table).
ENGINEER_COMMANDS = {
    "release_estop",
    "clear_faults",
    "start_mapping",
    "stop_mapping",
    "home_steering",
    "self_test",
    "calibrate",
}
ADMIN_COMMANDS = {"reboot"}


def _roles(dep: Any, out: set[str]) -> None:
    for d in dep.dependencies:
        q = getattr(d.call, "__qualname__", "")
        if q.startswith("require.") and d.call.__closure__:
            out.add(d.call.__closure__[0].cell_contents.value)
        elif q.endswith("current_principal"):
            out.add("operator")
        _roles(d, out)


def routes() -> dict[tuple[str, str], str]:
    found: dict[tuple[str, str], str] = {}
    for mod in MODULES:
        for r in mod.router.routes:
            if not isinstance(r, APIRoute):
                continue
            roles: set[str] = set()
            _roles(r.dependant, roles)
            role = max(roles, key=lambda n: Role(n).rank) if roles else "public"
            for m in r.methods:
                found[(m, r.path)] = role
    return found


def test_every_route_is_classified_and_matches_its_dependencies() -> None:
    found = routes()
    assert set(found) == set(POLICY), {
        "unclassified": sorted(set(found) - set(POLICY)),
        "missing": sorted(set(POLICY) - set(found)),
    }
    assert {k: v for k, v in found.items() if POLICY[k] != v} == {}


def test_command_roles_match_the_documented_table() -> None:
    eng = {c.value for c, r in COMMAND_MIN_ROLE.items() if r is Role.ENGINEER}
    adm = {c.value for c, r in COMMAND_MIN_ROLE.items() if r is Role.ADMIN}
    assert eng == ENGINEER_COMMANDS and adm == ADMIN_COMMANDS
    assert set(COMMAND_MIN_ROLE) == set(CommandName)


@pytest.mark.parametrize("who", ["operator", "engineer"])
def test_lower_roles_are_refused(offline_client: TestClient, who: str) -> None:
    admin = login(offline_client, "admin", ADMIN_PASSWORD)
    headers = add_user(offline_client, admin, f"u_{who}", who)
    rank = Role(who).rank
    checked = 0
    for (method, path), need in POLICY.items():
        if need == "public" or Role(need).rank <= rank:
            continue
        url = "/api/v1" + re.sub(r"\{[a-z_]+\}", "1", path)
        r = offline_client.request(method, url, headers=headers, json={})
        assert r.status_code == 403, (method, path, r.status_code, r.text)
        checked += 1
    assert checked > 0
    for cmd in sorted(ENGINEER_COMMANDS | ADMIN_COMMANDS):
        need = Role.ADMIN if cmd in ADMIN_COMMANDS else Role.ENGINEER
        if need.rank <= rank:
            continue
        r = offline_client.post(
            "/api/v1/agvs/1/commands", headers=headers, json={"command": cmd, "params": {}}
        )
        assert r.status_code in (400, 403), (cmd, r.status_code)  # control commands go via /control
