"""P3.4 flow through the real PC backend against simulated AGVs: battery management and auto-docking.

  .\\scripts\\robot.ps1 sim-serve -Count 2 -Battery 22                                   # terminal 1
  $env:FCS_ZENOH_CONNECT = "tcp/127.0.0.1:7448,tcp/127.0.0.1:7449"; .\\scripts\\backend.ps1   # terminal 2
  .\\.venv\\Scripts\\python.exe scripts\\battery_backend_e2e.py --data server\\data                # terminal 3

The hall world has a dock at (5, 15) facing north with a LiDAR marker plate 0.7 m ahead. AGV-01 (at A, battery
22 %, motion enabled) must, after a quiet minute, reserve the dock, drive the lanes to the staging pose, dock on the
marker (Nav2 docking server), charge (simulated contacts) up to 80 % in state CHARGING and stay docked; a goto
then undocks it first and gives the dock free. AGV-02 keeps motion disabled (never moves). REST only.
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
from fleet_api.formats import RouteGraph

NODES = [("A", 3.0, 3.0, "station", None), ("E", 5.0, 3.0, "waypoint", None), ("Y", 5.0, 12.0, "waypoint", None),
         ("D", 5.0, 15.0, "dock", math.pi / 2)]
LANES = [("AE", "A", "E"), ("EY", "E", "Y"), ("YD", "Y", "D")]
DOCK = (5.0, 15.0)


def graph_doc() -> dict[str, Any]:
    return RouteGraph.model_validate({
        "graph_id": "hall_dock", "version": 0, "map_id": "hall",
        "nodes": [{"id": i, "x": x, "y": y, "type": t, **({"heading": h} if h is not None else {})}
                  for i, x, y, t, h in NODES],
        "lanes": [{"id": i, "from": a, "to": b, "width_m": 1.2, "speed_limit": 0.5} for i, a, b in LANES],
    }).to_doc()


def latest(api: Api, path: str) -> int | None:
    doc = api.call("GET", "/" + path, ok=(200, 404))
    return int(doc["version"]) if doc and "version" in doc else None


def events(api: Api, agv: int, since: float) -> list[str]:
    return [e["message"] for e in sorted(api.call("GET", f"/events?agv_id={agv}&limit=500"), key=lambda e: e["ts"])
            if e["ts"] >= since]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8470")
    ap.add_argument("--data", default="server/data")
    ap.add_argument("--map-from", default="robot/docker/out/serve_data/agv_01/config/map/hall.msgpack")
    args = ap.parse_args()
    api = Api(args.url)
    text = (Path(args.data) / "initial_admin_password.txt").read_text()
    password = next(ln.split(":", 1)[1].strip() for ln in text.splitlines() if ln.lower().startswith("password:"))
    api.token = api.call("POST", "/auth/login", {"username": "admin", "password": password})["access_token"]

    step("AGVs online, localized, battery low (simulated)")
    for agv in (1, 2):
        api.wait(agv, "IDLE", lambda s, a: s.get("state") == "IDLE" and a.get("online")
                 and s.get("localization_score", 0) > 0.3, 240)
    s = api.agv(1)["status"]
    print(f"  AGV-01 battery {s['battery']['pct']:.1f}% charging={s['battery']['charging']}")
    assert s["battery"]["pct"] < 25.0  # below auto_charge_below_pct

    step("map, route graph with the dock, roster")
    rec = msgpack.unpackb(Path(args.map_from).read_bytes(), raw=False)["body"]
    api.call("POST", "/maps/import", {
        "map_id": "hall", "name": "hall", "resolution_m": rec["resolution_m"], "origin_x": rec["origin"]["x"],
        "origin_y": rec["origin"]["y"], "image_base64": base64.b64encode(rec["image_png"]).decode()}, ok=(201,))
    saved = api.call("PUT", "/route-graphs/hall_dock", {"doc": graph_doc(),
                                                        "base_version": latest(api, "route-graphs/hall_dock")})
    assert saved["validation"]["ok"], saved["validation"]
    out = api.call("POST", "/route-graphs/hall_dock/publish", {"agv_ids": [1, 2], "version": saved["version"],
                                                               "activate": True})
    assert all(r["ok"] for r in out["results"].values()), out
    api.call("PUT", "/fleet/roster", {"agv_ids": [1, 2]})

    step("AGV-01: motion enabled -> after a quiet minute it goes to charge by itself")
    t_start = time.time()
    assert api.command(1, "enable_motion")["ok"]
    api.wait(1, "motion enabled", lambda s, _: s.get("motion_enabled"), 10)
    time.sleep(30)
    s = api.agv(1)["status"]
    assert s["state"] == "IDLE", s["state"]  # not before the quiet time
    a = api.wait(1, "auto-charge started", lambda s, _: (s.get("mission") or {}).get("mission_id") == "auto-charge",
                 60)
    print(f"  auto-charge started after {time.time() - t_start:.0f} s at {a['status']['battery']['pct']:.1f}%")
    a = api.wait(1, "charging", lambda s, _: s.get("state") == "CHARGING", 240)
    s = a["status"]
    err = math.hypot(s["pose"]["x"] - DOCK[0], s["pose"]["y"] - DOCK[1])
    print(f"  CHARGING after {time.time() - t_start:.0f} s: {err:.3f} m from the dock pose, heading "
          f"{s['pose']['theta']:.2f} rad, current {s['battery']['current_a']:.1f} A")
    assert err < 0.1 and s["battery"]["charging"]
    a = api.wait(1, "charged", lambda s, _: s.get("state") == "IDLE", 600)
    s = a["status"]
    print(f"  charged to {s['battery']['pct']:.1f}% after {time.time() - t_start:.0f} s, mission={s['mission']}")
    assert s["battery"]["pct"] >= 79.0 and s["mission"]["state"] == "done"
    time.sleep(70)
    s = api.agv(1)["status"]
    assert s["state"] == "IDLE" and math.hypot(s["pose"]["x"] - DOCK[0], s["pose"]["y"] - DOCK[1]) < 0.1
    ev = events(api, 1, t_start)
    for needle in ("charger D reserved", "docking at D", "docked at D", "charging at D"):
        assert any(needle in e for e in ev), needle

    step("AGV-01: goto A -> undocks first, gives the dock free, drives back")
    assert not api.command(1, "goto_pose", ok=(200,), x=3.0, y=3.0)["ok"]  # docked: free goals refused
    t1 = time.time()
    assert api.command(1, "goto_node", node_id="A")["ok"]
    time.sleep(1.5)
    a = api.wait(1, "back at A", lambda s, _: s.get("state") == "IDLE", 240)
    s = a["status"]
    ev = events(api, 1, t1)
    print(f"  {math.hypot(s['pose']['x'] - 3.0, s['pose']['y'] - 3.0):.2f} m from A; events: "
          f"{[e for e in ev if 'dock' in e or 'left' in e]}")
    assert any("undocking from D" in e for e in ev) and any("left D" in e for e in ev)
    assert math.hypot(s["pose"]["x"] - 3.0, s["pose"]["y"] - 3.0) < 0.3
    s2 = api.agv(2)["status"]
    assert s2["state"] == "IDLE" and math.hypot(s2["pose"]["x"] - 3.0, s2["pose"]["y"] - 5.0) < 0.2
    print("ALL STEPS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
