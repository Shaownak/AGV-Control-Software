"""Map Studio v1 flow against fake AGVs over real Zenoh: SLAM -> map -> route graph -> publish -> goal."""

from __future__ import annotations

import base64
import io
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fake_agv import demo_site
from fake_agv.fleet import FakeFleet, FleetRates, build_fleet
from fastapi.testclient import TestClient
from fleet_api.session import ZenohSettings
from PIL import Image

from fcs_server.app import create_app

from .conftest import ADMIN_PASSWORD, add_user, login, make_settings

PORT = 17_470
COUNT = 2
MAP_ID = "hall_main"


def wait_for(pred: Callable[[], bool], timeout: float = 8.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.1)
    return pred()


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    tmp: Path = tmp_path_factory.mktemp("plans")
    graph = demo_site.demo_graph()
    missions = [demo_site.demo_mission(graph, i) for i in range(COUNT)]
    agvs = build_fleet(
        COUNT, graph, missions, demo_site.spawn_poses(graph, COUNT), time.time(), demo_site.ROOM
    )
    fleet = FakeFleet(
        agvs, ZenohSettings(listen=[f"tcp/127.0.0.1:{PORT}"], multicast_scouting=False), FleetRates()
    )
    fleet.start()
    app = create_app(make_settings(tmp, zenoh_connect=[f"tcp/127.0.0.1:{PORT}"]))
    with TestClient(app) as client:
        admin = login(client, "admin", ADMIN_PASSWORD)
        e = {
            "client": client,
            "app": app,
            "admin": admin,
            "eng": add_user(client, admin, "erik", "engineer"),
            "op": add_user(client, admin, "olga", "operator"),
        }

        def ready() -> bool:
            views = client.get("/api/v1/agvs", headers=admin).json()
            return len(views) == COUNT and all(v["online"] and v["status"]["state"] == "IDLE" for v in views)

        assert wait_for(ready, 10.0)
        yield e
    fleet.stop()


def status(e: dict[str, Any], agv_id: int) -> dict[str, Any]:
    data: dict[str, Any] = e["client"].get(f"/api/v1/agvs/{agv_id}", headers=e["admin"]).json()["status"]
    return data


def test_1_slam_creates_map_on_pc(env: dict[str, Any]) -> None:
    c, eng, op = env["client"], env["eng"], env["op"]
    assert c.post("/api/v1/agvs/1/mapping/start", headers=op).status_code == 403
    auto = c.post("/api/v1/agvs/1/mapping/start", headers=eng, json={"auto": True})
    assert (
        "auto mapping" in auto.text and status(env, 1)["mapping"] is False
    )  # reaches the AGV, which refuses it
    r = c.post("/api/v1/agvs/1/mapping/start", headers=eng)
    assert r.status_code == 200 and r.json()["ok"], r.text
    # The map grows on the PC while mapping; `after` only returns a newer one.
    url = "/api/v1/agvs/1/live-map"
    assert wait_for(lambda: c.get(url, headers=op).status_code == 200)
    live = c.get(url, headers=op).json()
    with Image.open(io.BytesIO(base64.b64decode(live["image_base64"]))) as img:
        assert img.size == (live["width"], live["height"])
        assert {0, 205, 254} <= set(img.tobytes())  # walls, unexplored, free floor
    assert status(env, 1)["mapping"] is True
    assert wait_for(lambda: c.get(url, headers=op, params={"after": live["stamp"]}).status_code == 200)
    newest = c.get(url, headers=op).json()["stamp"]
    assert newest > live["stamp"]
    assert c.get(url, headers=op, params={"after": newest}).status_code == 204
    assert c.get("/api/v1/agvs/2/live-map", headers=op).status_code == 404  # not mapping
    r = c.post("/api/v1/agvs/1/mapping/stop", headers=eng, json={"map_id": MAP_ID, "name": "Main hall"})
    assert r.status_code == 200, r.text
    meta = r.json()
    assert meta["map_id"] == MAP_ID and meta["version"] == 1 and meta["source_agv"] == 1
    assert meta["name"] == "Main hall"
    img = c.get(f"/api/v1/maps/{MAP_ID}/image", headers=op)
    with Image.open(io.BytesIO(img.content)) as decoded:
        assert decoded.size == (meta["width"], meta["height"])
    assert wait_for(lambda: c.get(url, headers=op).status_code == 404)  # no stale live map after saving
    # Stopping again: mapping is no longer running on the AGV.
    assert c.post("/api/v1/agvs/1/mapping/stop", headers=eng, json={"map_id": MAP_ID}).status_code == 409


def test_2_route_graph_checked_against_map(env: dict[str, Any]) -> None:
    c, eng, op = env["client"], env["eng"], env["op"]
    doc = demo_site.demo_graph().model_copy(update={"map_id": MAP_ID}).to_doc()
    v = c.post("/api/v1/route-graphs/validate", headers=op, json={"doc": doc}).json()
    assert v["ok"], v
    in_wall = dict(doc, nodes=[dict(doc["nodes"][0], x=0.0), *doc["nodes"][1:]])
    v = c.post("/api/v1/route-graphs/validate", headers=op, json={"doc": in_wall}).json()
    assert not v["ok"] and any("occupied" in err for err in v["errors"]), v
    outside = dict(doc, nodes=[dict(doc["nodes"][0], x=80.0), *doc["nodes"][1:]])
    v = c.post("/api/v1/route-graphs/validate", headers=op, json={"doc": outside}).json()
    assert any("outside the map" in err for err in v["errors"])
    assert c.put("/api/v1/route-graphs/demo_hall", headers=op, json={"doc": doc}).status_code == 403
    for expected in (1, 2):  # v1 equals the AGVs' preloaded graph; v2 is newer
        r = c.put("/api/v1/route-graphs/demo_hall", headers=eng, json={"doc": doc})
        assert r.status_code == 200 and r.json()["version"] == expected


def test_2b_goal_on_map_unknown_to_pc_warns(env: dict[str, Any]) -> None:
    """Before anything is published, AGV 2 runs on demo_hall_map, which the PC does not have."""
    assert status(env, 2)["map_id"] == "demo_hall_map"
    r = env["client"].post("/api/v1/agvs/2/goal", headers=env["op"], json={"x": 15.0, "y": 4.0})
    assert r.status_code == 200 and r.json()["reply"]["ok"], r.text
    assert any("not on the PC" in w for w in r.json()["warnings"])
    env["client"].post("/api/v1/agvs/2/commands", headers=env["op"], json={"command": "cancel_mission"})


def test_3_publish_route_graph_and_rollback(env: dict[str, Any]) -> None:
    c, eng = env["client"], env["eng"]
    r = c.post("/api/v1/route-graphs/demo_hall/publish", headers=eng, json={"agv_ids": [1, 2]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["version"] == 2 and all(res["ok"] for res in out["results"].values()), out
    items = c.get("/api/v1/agvs/1/config/route_graph", headers=eng).json()
    assert [(i["doc_id"], i["version"], i["active"]) for i in items] == [("demo_hall", 2, True)]
    assert wait_for(lambda: status(env, 1)["route_graph_version"] == 2)
    old = c.post(
        "/api/v1/route-graphs/demo_hall/publish", headers=eng, json={"agv_ids": [1], "version": 1}
    ).json()
    assert old["results"]["1"]["ok"] is False and "older" in old["results"]["1"]["message"]
    forced = c.post(
        "/api/v1/route-graphs/demo_hall/publish",
        headers=eng,
        json={"agv_ids": [1], "version": 1, "force": True},
    ).json()
    assert forced["results"]["1"]["ok"] is True
    assert (
        c.post("/api/v1/route-graphs/demo_hall/publish", headers=eng, json={"agv_ids": [9]}).status_code
        == 404
    )


def test_4_publish_map_and_activate(env: dict[str, Any]) -> None:
    c, eng = env["client"], env["eng"]
    r = c.post(f"/api/v1/maps/{MAP_ID}/publish", headers=eng, json={"agv_ids": [1]})
    res = r.json()["results"]["1"]
    assert res["ok"] and res["activated"], res
    assert wait_for(lambda: status(env, 1)["map_id"] == MAP_ID)


def test_5_mission_publish_and_start(env: dict[str, Any]) -> None:
    c, eng, op = env["client"], env["eng"], env["op"]
    mission = demo_site.demo_mission(demo_site.demo_graph(), 0).to_doc()
    mission["mission_id"] = "studio_loop"
    r = c.put("/api/v1/missions/studio_loop", headers=eng, json={"doc": mission})
    assert r.status_code == 200 and r.json()["validation"]["ok"], r.text
    out = c.post("/api/v1/missions/studio_loop/publish", headers=eng, json={"agv_ids": [1]}).json()
    assert out["results"]["1"]["ok"], out
    r = c.post(
        "/api/v1/agvs/1/commands",
        headers=op,
        json={"command": "start_mission", "params": {"mission_id": "studio_loop"}},
    )
    assert r.json()["ok"] and r.json()["state"] == "RUNNING_MISSION", r.text
    bad = dict(mission, mission_id="broken", steps=[{"type": "go_to", "target": "NOWHERE"}])
    c.put("/api/v1/missions/broken", headers=eng, json={"doc": bad})
    assert c.post("/api/v1/missions/broken/publish", headers=eng, json={"agv_ids": [1]}).status_code == 400
    c.post("/api/v1/agvs/1/commands", headers=op, json={"command": "cancel_mission"})


def test_6_navigation_goals(env: dict[str, Any]) -> None:
    c, op = env["client"], env["op"]
    r = c.post("/api/v1/agvs/1/goal", headers=op, json={"x": 15.0, "y": 4.0})
    assert r.status_code == 200 and r.json()["reply"]["ok"] and r.json()["warnings"] == [], r.text
    assert c.post("/api/v1/agvs/1/goal", headers=op, json={"x": 0.0, "y": 10.0}).status_code == 400  # wall
    assert (
        c.post("/api/v1/agvs/1/goal", headers=op, json={"x": 60.0, "y": 60.0}).status_code == 400
    )  # outside
    assert c.post("/api/v1/agvs/1/goal", headers=op, json={"x": 1.0}).status_code == 422
    assert (
        c.post("/api/v1/agvs/1/goal", headers=op, json={"node_id": "C1", "x": 1.0, "y": 1.0}).status_code
        == 422
    )
    r = c.post("/api/v1/agvs/1/goal", headers=op, json={"node_id": "C1"})
    assert r.json()["reply"]["ok"]
    # AGV 2 got the route graph that references hall_main, so its goals are checked too.
    assert status(env, 2)["map_id"] == MAP_ID
    assert c.post("/api/v1/agvs/2/goal", headers=op, json={"x": 0.0, "y": 10.0}).status_code == 400


def test_7_publications_and_audit(env: dict[str, Any]) -> None:
    c, admin = env["client"], env["admin"]
    env["app"].state.fcs.store.flush()
    actions = {a["action"] for a in c.get("/api/v1/audit", headers=admin, params={"limit": 500}).json()}
    assert {
        "save_map",
        "save_route_graph",
        "publish_route_graph",
        "publish_map",
        "save_mission",
        "publish_mission",
        "goto_pose",
        "goto_node",
        "start_mapping",
        "stop_mapping",
    } <= actions


def test_8_site_roster_published_to_agvs(env: dict[str, Any]) -> None:
    c, admin, eng, op = env["client"], env["admin"], env["eng"], env["op"]
    assert c.get("/api/v1/fleet/roster", headers=op).json()["roster"] is None
    assert c.put("/api/v1/fleet/roster", headers=op, json={"agv_ids": [1, 2]}).status_code == 403
    bad = c.put("/api/v1/fleet/roster", headers=eng, json={"agv_ids": [1], "out_of_service": [2]})
    assert bad.status_code == 400
    r = c.put("/api/v1/fleet/roster", headers=eng, json={"agv_ids": [1, 2], "out_of_service": [2]}).json()
    assert r["roster"]["agv_ids"] == [1, 2] and r["roster"]["out_of_service"] == [2]
    assert all(res["ok"] for res in r["results"].values()) and set(r["results"]) == {"1", "2"}
    v1 = r["roster"]["roster_version"]
    stored = c.get("/api/v1/agvs/1/config/roster", headers=admin).json()
    assert stored and stored[0]["doc_id"] == "site" and stored[0]["version"] == v1
    r2 = c.put("/api/v1/fleet/roster", headers=eng, json={"agv_ids": [1, 2]}).json()
    assert r2["roster"]["roster_version"] > v1  # always increasing (AGVs refuse older versions)
    assert c.get("/api/v1/fleet/roster", headers=op).json()["roster"]["out_of_service"] == []
    env["app"].state.fcs.store.flush()
    actions = {a["action"] for a in c.get("/api/v1/audit", headers=admin, params={"limit": 500}).json()}
    assert {"set_roster", "publish_roster"} <= actions


def test_9_detection_rules_published_to_agvs(env: dict[str, Any]) -> None:
    c, admin, eng, op = env["client"], env["admin"], env["eng"], env["op"]
    assert c.get("/api/v1/fleet/detection-rules", headers=op).json()["detection_rules"] is None
    rules = [
        {"name": "person-slow", "class_name": "person", "within_m": 4, "action": "slow", "speed_m_s": 0.2},
        {"name": "forklift-stop", "class_name": "forklift", "within_m": 5, "action": "stop"},
    ]
    assert c.put("/api/v1/fleet/detection-rules", headers=op, json={"rules": rules}).status_code == 403
    bad = [{"name": "x", "class_name": "person", "within_m": 4, "action": "slow"}]  # slow without speed
    assert c.put("/api/v1/fleet/detection-rules", headers=eng, json={"rules": bad}).status_code == 422
    r = c.put("/api/v1/fleet/detection-rules", headers=eng, json={"rules": rules}).json()
    assert [x["name"] for x in r["detection_rules"]["rules"]] == ["person-slow", "forklift-stop"]
    assert r["results"] and all(res["ok"] for res in r["results"].values())
    stored = c.get("/api/v1/agvs/1/config/detection_rules", headers=admin).json()
    assert stored and stored[0]["doc_id"] == "site"
    env["app"].state.fcs.store.flush()
    actions = {a["action"] for a in c.get("/api/v1/audit", headers=admin, params={"limit": 500}).json()}
    assert {"set_detection_rules", "publish_detection_rules"} <= actions


def test_10_params_versions_publish_and_rollback(env: dict[str, Any]) -> None:
    c, admin, eng, op = env["client"], env["admin"], env["eng"], env["op"]
    cat = c.get("/api/v1/params/catalog", headers=op).json()
    assert {"odometry.linear_scale", "lidar.yaw_rad", "camera.front.fx"} <= {s["name"] for s in cat}
    assert c.get("/api/v1/agvs/1/params", headers=op).json()["params"] is None
    body = {"values": {"odometry.linear_scale": 1.03}, "note": "odometry wizard", "base_version": 0}
    assert c.put("/api/v1/agvs/1/params", headers=op, json=body).status_code == 403
    bad = {"values": {"odometry.linear_scale": 3.0}}
    assert c.put("/api/v1/agvs/1/params", headers=eng, json=bad).status_code == 400
    r = c.put("/api/v1/agvs/1/params", headers=eng, json=body).json()
    assert r["params"]["params_version"] == 1 and r["results"]["1"]["ok"], r
    assert r["live"] == ["odometry.linear_scale"] and r["restart"] == []
    assert c.put("/api/v1/agvs/1/params", headers=eng, json=body).status_code == 409  # stale base_version
    r2 = c.put(
        "/api/v1/agvs/1/params",
        headers=eng,
        json={"values": {"odometry.linear_scale": 1.03, "lidar.yaw_rad": 3.10}, "base_version": 1},
    ).json()
    assert r2["params"]["params_version"] == 2 and r2["restart"] == ["lidar.yaw_rad"]
    rb = c.post("/api/v1/agvs/1/params/rollback", headers=eng, json={"version": 1}).json()
    assert rb["params"]["params_version"] == 3 and rb["params"]["based_on"] == 1
    assert rb["params"]["values"] == {"odometry.linear_scale": 1.03} and rb["restart"] == ["lidar.yaw_rad"]
    vers = c.get("/api/v1/agvs/1/params/versions", headers=op).json()
    assert [v["version"] for v in vers] == [1, 2, 3] and vers[2]["note"] == "rollback to v1"
    assert vers[1]["changed"] == ["lidar.yaw_rad"] and vers[1]["created_by"] == "erik"
    assert c.get("/api/v1/agvs/1/params", headers=op).json()["agv_version"] == 3
    assert c.get("/api/v1/agvs/1/params?version=2", headers=op).json()["params"]["params_version"] == 2
    assert c.post("/api/v1/agvs/1/params/rollback", headers=eng, json={"version": 9}).status_code == 404
    env["app"].state.fcs.store.flush()
    actions = {a["action"] for a in c.get("/api/v1/audit", headers=admin, params={"limit": 500}).json()}
    assert {"set_params", "rollback_params", "publish_params"} <= actions
