"""P3.2 flow through the real PC backend against simulated AGVs running the full ROS stack + agv_agent + agv_route.

  .\\scripts\\robot.ps1 sim-serve -Count 2                                         # terminal 1 (traffic_mode peer)
  $env:FCS_ZENOH_CONNECT = "tcp/127.0.0.1:7448,tcp/127.0.0.1:7449"; .\\scripts\\backend.ps1   # terminal 2
  .\\.venv\\Scripts\\python.exe scripts\\mission_backend_e2e.py --data server\\data          # terminal 3

REST only (what the UI uses): import the AGVs' hall map on the PC, save + publish a route graph and a mission
program, then on AGV-01 run the mission loop along the lanes (progress, loaded flag), pause / explicit resume of a
goto_node, and on AGV-02 a goto_node through a lock zone, which must stop at the stop line because no traffic
manager grants zones yet (safety rule 7). Stdlib + fleet_api. Exit code 0 = passed.
"""

from __future__ import annotations

import argparse
import base64
import math
import sys
import time
from pathlib import Path
from typing import Any

import msgpack
from agent_backend_e2e import Api, step
from fleet_api.formats import MissionProgram, RouteGraph

# Hall world (robot/agv_bringup/worlds/hall.yaml): AGV-01 starts at (3, 3), AGV-02 at (3, 5) (sim_serve.sh).
NODES = [("A", 3.0, 3.0, "station"), ("P", 8.5, 3.0, "waypoint"), ("K", 12.5, 3.0, "charger"),
         ("Q", 8.5, 7.0, "waypoint"), ("S", 8.5, 13.0, "station"), ("T", 13.0, 7.0, "station"),
         ("B", 3.0, 5.0, "waypoint"), ("W", 3.0, 7.0, "waypoint")]
LANES = [("AP", "A", "P", None), ("PK", "P", "K", None), ("PQ", "P", "Q", "X"), ("QS", "Q", "S", None),
         ("QT", "Q", "T", "X"), ("WQ", "W", "Q", "X"), ("BW", "B", "W", None)]
STOP_LINE_M = 0.5  # agv_route RouteParams.lock_stop_distance_m


def graph_doc() -> dict[str, Any]:
    return RouteGraph.model_validate({
        "graph_id": "hall", "version": 0, "map_id": "hall",
        "nodes": [{"id": i, "x": x, "y": y, "type": t} for i, x, y, t in NODES],
        "lanes": [{"id": i, "from": a, "to": b, "width_m": 1.2, "speed_limit": 0.5,
                   **({"lock_zone_id": z} if z else {})} for i, a, b, z in LANES],
    }).to_doc()


def mission_doc() -> dict[str, Any]:
    return MissionProgram.model_validate({
        "mission_id": "shuttle", "version": 0, "name": "A <-> K shuttle", "route_graph_id": "hall",
        "steps": [{"type": "go_to", "target": "K", "loaded_after": True}, {"type": "wait_s", "value": 3},
                  {"type": "go_to", "target": "A", "loaded_after": False}, {"type": "loop", "value": 2}],
    }).to_doc()


def latest(api: Api, path: str) -> int | None:
    """Version the next save is based on (None for a new document), so the check can be run again."""
    doc = api.call("GET", "/" + path, ok=(200, 404))
    return int(doc["version"]) if doc and "version" in doc else None


def dist(s: dict[str, Any], x: float, y: float) -> float:
    return math.hypot(s["pose"]["x"] - x, s["pose"]["y"] - y)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8470")
    ap.add_argument("--data", default="server/data", help="backend data dir (initial admin password)")
    ap.add_argument("--map-from", default="robot/docker/out/serve_data/agv_01/config/map/hall.msgpack",
                    help="the AGVs' seeded hall map (config store record)")
    args = ap.parse_args()
    api = Api(args.url)
    text = (Path(args.data) / "initial_admin_password.txt").read_text()
    password = next(ln.split(":", 1)[1].strip() for ln in text.splitlines() if ln.lower().startswith("password:"))
    api.token = api.call("POST", "/auth/login", {"username": "admin", "password": password})["access_token"]

    step("two simulated AGVs online and IDLE, localized on the hall map")
    for agv in (1, 2):
        api.wait(agv, "IDLE", lambda s, a: s.get("state") == "IDLE" and a.get("online")
                 and s.get("localization_score", 0) > 0.3, 240)

    step("the hall map on the PC (from the AGVs' store), route graph + mission saved and published")
    rec = msgpack.unpackb(Path(args.map_from).read_bytes(), raw=False)["body"]
    api.call("POST", "/maps/import", {
        "map_id": "hall", "name": "hall", "resolution_m": rec["resolution_m"],
        "origin_x": rec["origin"]["x"], "origin_y": rec["origin"]["y"],
        "image_base64": base64.b64encode(rec["image_png"]).decode()}, ok=(201,))
    saved = api.call("PUT", "/route-graphs/hall", {"doc": graph_doc(), "base_version": latest(api, "route-graphs/hall")})
    print(f"  graph v{saved['version']}: valid={saved['validation']['ok']} warnings={saved['validation']['warnings']}")
    assert saved["validation"]["ok"], saved["validation"]
    out = api.call("POST", "/route-graphs/hall/publish", {"agv_ids": [1, 2], "version": saved["version"],
                                                          "activate": True})
    print(f"  graph publish: {[(i, r['ok'], r['message']) for i, r in out['results'].items()]}")
    assert all(r["ok"] for r in out["results"].values())
    m = api.call("PUT", "/missions/shuttle", {"doc": mission_doc(), "base_version": latest(api, "missions/shuttle")})
    assert m["validation"]["ok"], m["validation"]
    out = api.call("POST", "/missions/shuttle/publish", {"agv_ids": [1], "version": m["version"]})
    print(f"  mission publish: {[(i, r['ok'], r['message']) for i, r in out['results'].items()]}")
    assert all(r["ok"] for r in out["results"].values())
    for agv in (1, 2):
        assert api.command(agv, "enable_motion")["ok"]
        api.wait(agv, "motion enabled", lambda s, _: s.get("motion_enabled"), 10)

    step("AGV-02: goto_node T crosses lock zone X -> stops at the stop line (no traffic manager yet)")
    assert api.command(2, "goto_node", node_id="T")["ok"]
    stop = (3.0, 7.0 - STOP_LINE_M)
    api.wait(2, "at the stop line", lambda s, _: (s.get("mission") or {}).get("state") == "waiting"
             and dist(s, *stop) < 0.3 and abs(s["velocity"]["vx"]) + abs(s["velocity"]["vy"]) < 0.02, 120)
    time.sleep(10)  # and it stays there: never enters a zone it cannot confirm is free
    s = api.agv(2)["status"]
    print(f"  AGV-02 {s['state']} mission={s['mission']} at ({s['pose']['x']:.2f}, {s['pose']['y']:.2f}),"
          f" {dist(s, *stop):.2f} m from the stop line")
    assert s["state"] == "RUNNING_MISSION" and dist(s, *stop) < 0.3 and s["pose"]["y"] < 7.0 - 0.2

    step("AGV-01: mission 'shuttle' (A -> K, wait, back to A, loop 2) from the AGV's storage")
    t0 = time.monotonic()
    assert api.command(1, "start_mission", mission_id="shuttle")["ok"]
    seen_steps, loaded_seen, near_k, path_seen = set(), False, math.inf, 0
    while time.monotonic() - t0 < 400:
        a = api.agv(1)
        s = a["status"]
        mission = s.get("mission") or {}
        seen_steps.add((mission.get("step"), mission.get("state")))
        loaded_seen |= bool(s.get("loaded"))
        near_k = min(near_k, dist(s, 12.5, 3.0))
        path_seen = max(path_seen, len((a.get("path") or {}).get("poses", [])))
        if s["state"] == "IDLE" and mission.get("state") in ("done", "failed", "cancelled"):
            break
        time.sleep(0.5)
    s = api.agv(1)["status"]
    print(f"  {s['state']} mission={s['mission']} after {time.monotonic() - t0:.0f} s; closest to K "
          f"{near_k:.2f} m; final {dist(s, 3.0, 3.0):.2f} m from A; steps/states seen {sorted(map(str, seen_steps))}")
    assert s["mission"]["state"] == "done" and near_k < 0.3 and dist(s, 3.0, 3.0) < 0.3
    assert loaded_seen and not s["loaded"]

    step("AGV-01: goto_node K, pause (stands still, never resumes by itself), resume, arrives")
    assert api.command(1, "goto_node", node_id="K")["ok"]
    time.sleep(6)
    assert api.command(1, "pause")["ok"]
    a = api.wait(1, "PAUSED", lambda s, _: s.get("state") == "PAUSED", 10)
    time.sleep(2)
    p1 = api.agv(1)["status"]
    time.sleep(4)
    p2 = api.agv(1)["status"]
    moved = math.hypot(p2["pose"]["x"] - p1["pose"]["x"], p2["pose"]["y"] - p1["pose"]["y"])
    print(f"  paused at ({p2['pose']['x']:.2f}, {p2['pose']['y']:.2f}), moved {moved:.3f} m in 4 s, "
          f"mission={p2['mission']}")
    assert p2["state"] == "PAUSED" and moved < 0.05 and p2["mission"]["state"] == "paused"
    assert api.command(1, "resume")["ok"]
    time.sleep(1.5)
    a = api.wait(1, "arrived", lambda s, _: s.get("state") == "IDLE", 120)
    print(f"  {a['status']['state']} {dist(a['status'], 12.5, 3.0):.2f} m from K, mission={a['status']['mission']}")
    assert dist(a["status"], 12.5, 3.0) < 0.3 and a["status"]["mission"]["state"] == "done"

    step("AGV-02 still holding before zone X; cancel -> IDLE")
    s = api.agv(2)["status"]
    assert s["state"] == "RUNNING_MISSION" and dist(s, *stop) < 0.3
    assert api.command(2, "cancel_mission")["ok"]
    api.wait(2, "IDLE", lambda s, _: s.get("state") == "IDLE", 10)

    audit = api.call("GET", "/audit")
    items = audit if isinstance(audit, list) else audit.get("items", [])
    names = [str(i.get("action", "")) + " " + str(i.get("details", "")) for i in items]
    print(f"  audit entries: {len(items)}; start_mission logged: {any('start_mission' in n for n in names)}")
    assert any("start_mission" in n for n in names)
    print("ALL STEPS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
