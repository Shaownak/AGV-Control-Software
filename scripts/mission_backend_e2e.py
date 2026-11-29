"""P3.2/P3.3 flow through the real PC backend against simulated AGVs (full ROS stack + agv_agent, agv_route,
agv_traffic).

  .\\scripts\\robot.ps1 sim-serve -Count 2                                         # terminal 1 (traffic_mode peer)
  $env:FCS_ZENOH_CONNECT = "tcp/127.0.0.1:7448,tcp/127.0.0.1:7449"; .\\scripts\\backend.ps1   # terminal 2
  .\\.venv\\Scripts\\python.exe scripts\\mission_backend_e2e.py --data server\\data          # terminal 3

REST only (what the UI uses): import the AGVs' hall map on the PC, save + publish a route graph, a mission program
and the site roster; then both AGVs cross lock zone X at the same time (the AGVs coordinate it among themselves:
never both inside, the second waits at its stop line - safety rule 7); then AGV-01 runs the mission loop along the
lanes (progress, loaded flag) and a goto_node with pause / explicit resume. Stdlib + fleet_api. Exit 0 = passed.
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
         ("QT", "Q", "T", None), ("WQ", "W", "Q", "X"), ("BW", "B", "W", None)]
ZONE_X = [((8.5, 3.0), (8.5, 7.0)), ((3.0, 7.0), (8.5, 7.0))]  # lanes PQ and WQ
LANE_HALF_WIDTH_M = 0.6
FOOTPRINT_RADIUS_M = 0.45  # agv_route / agv_traffic footprint_radius_m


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


def in_zone_x(s: dict[str, Any]) -> bool:
    """The AGV's footprint touches a lane corridor of zone X (an AGV at its stop line stays 0.5 m clear)."""
    px, py = s["pose"]["x"], s["pose"]["y"]
    for (x0, y0), (x1, y1) in ZONE_X:
        dx, dy = x1 - x0, y1 - y0
        t = max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / (dx * dx + dy * dy)))
        if math.hypot(px - (x0 + t * dx), py - (y0 + t * dy)) <= LANE_HALF_WIDTH_M + FOOTPRINT_RADIUS_M:
            return True
    return False


def zone_intervals(api: Api, agv: int, since: float) -> list[tuple[float, float]]:
    """(granted, released) times of zone X from the AGV's events."""
    events = sorted((e for e in api.call("GET", f"/events?agv_id={agv}&limit=500") if e["ts"] >= since),
                    key=lambda e: e["ts"])
    out: list[tuple[float, float]] = []
    start = None
    for e in events:
        if "zone X granted" in e["message"]:
            start = e["ts"]
        elif "released zone X" in e["message"] and start is not None:
            out.append((start, e["ts"]))
            start = None
    if start is not None:
        out.append((start, math.inf))
    return out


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

    step("site roster [1, 2] from the PC (stored on both AGVs: their zone-lock quorum base)")
    r = api.call("PUT", "/fleet/roster", {"agv_ids": [1, 2]})
    print(f"  roster v{r['roster']['roster_version']}: {[(i, x['ok']) for i, x in r['results'].items()]}")
    assert all(x["ok"] for x in r["results"].values())

    step("AGV-01 -> S and AGV-02 -> T at the same time: both cross zone X, one at a time")
    t_start = time.time()
    assert api.command(1, "goto_node", node_id="S")["ok"]
    assert api.command(2, "goto_node", node_id="T")["ok"]
    time.sleep(1.5)
    both_inside, waited, min_gap = 0, set(), math.inf
    t0 = time.monotonic()
    while time.monotonic() - t0 < 300:
        s1, s2 = api.agv(1)["status"], api.agv(2)["status"]
        if in_zone_x(s1) and in_zone_x(s2):
            both_inside += 1
            if both_inside <= 3:
                print(f"  both inside at {time.time() - t_start:.1f} s: AGV-01 ({s1['pose']['x']:.2f}, "
                      f"{s1['pose']['y']:.2f}) AGV-02 ({s2['pose']['x']:.2f}, {s2['pose']['y']:.2f})")
        min_gap = min(min_gap, dist(s1, s2["pose"]["x"], s2["pose"]["y"]))
        for agv, s in ((1, s1), (2, s2)):
            if (s.get("mission") or {}).get("state") == "waiting":
                waited.add(agv)
        if s1["state"] == "IDLE" and s2["state"] == "IDLE":
            break
        time.sleep(0.3)
    s1, s2 = api.agv(1)["status"], api.agv(2)["status"]
    iv1, iv2 = zone_intervals(api, 1, t_start), zone_intervals(api, 2, t_start)
    overlap = any(a0 < b1 and b0 < a1 for a0, a1 in iv1 for b0, b1 in iv2)
    print(f"  after {time.monotonic() - t0:.0f} s: AGV-01 {dist(s1, 8.5, 13.0):.2f} m from S, AGV-02 "
          f"{dist(s2, 13.0, 7.0):.2f} m from T; waited at a stop line: {sorted(waited)}; samples with both in "
          f"zone X: {both_inside}; closest the AGVs came: {min_gap:.2f} m")
    print(f"  zone X held: AGV-01 {[(round(a - t_start, 1), round(b - t_start, 1)) for a, b in iv1]}, "
          f"AGV-02 {[(round(a - t_start, 1), round(b - t_start, 1)) for a, b in iv2]} s; overlap: {overlap}")
    assert s1["state"] == "IDLE" and s2["state"] == "IDLE"
    assert dist(s1, 8.5, 13.0) < 0.3 and dist(s2, 13.0, 7.0) < 0.3
    assert iv1 and iv2 and not overlap and both_inside == 0 and waited
    assert all(b < math.inf for _, b in iv1 + iv2)  # both released the zone after leaving it

    step("AGV-01: mission 'shuttle' (from S to K through zone X, wait, A, loop 2) from the AGV's storage")
    t0 = time.monotonic()
    assert api.command(1, "start_mission", mission_id="shuttle")["ok"]
    api.wait(1, "mission started", lambda s, _: (s.get("mission") or {}).get("mission_id") == "shuttle", 10)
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

    audit = api.call("GET", "/audit")
    items = audit if isinstance(audit, list) else audit.get("items", [])
    names = [str(i.get("action", "")) + " " + str(i.get("details", "")) for i in items]
    print(f"  audit entries: {len(items)}; start_mission logged: {any('start_mission' in n for n in names)}")
    assert any("start_mission" in n for n in names)
    print("ALL STEPS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
