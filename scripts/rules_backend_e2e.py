"""P3.5 flow through the real PC backend: detection rules published from the PC and enforced on the AGV.

  .\\scripts\\robot.ps1 sim-serve -Count 2                                                # terminal 1
  $env:FCS_ZENOH_CONNECT = "tcp/127.0.0.1:7448,tcp/127.0.0.1:7449"; .\\scripts\\backend.ps1   # terminal 2
  .\\.venv\\Scripts\\python.exe scripts\\rules_backend_e2e.py --data server\\data                  # terminal 3

The simulated cameras (agv_vision mock scene) keep seeing a 'person'. With a slow rule AGV-01 must drive its
goto at no more than the rule speed; with a stop rule it must stand still (DETECTION-STOP, mission waiting) and
continue by itself once the rules are removed. REST only.
"""

from __future__ import annotations

import argparse
import base64
import math
import sys
import time
from pathlib import Path

import msgpack
from agent_backend_e2e import Api, step
from mission_backend_e2e import graph_doc, latest

SLOW_M_S = 0.15


def speed(s: dict) -> float:  # type: ignore[type-arg]
    return math.hypot(s["velocity"]["vx"], s["velocity"]["vy"])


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

    step("AGVs online; map + route graph + roster")
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline and not all(api.call("GET", f"/agvs/{i}", ok=(200, 404)).get("agv_id")
                                                    for i in (1, 2)):
        time.sleep(2)  # registered once their first message reached the backend
    for agv in (1, 2):
        api.wait(agv, "IDLE", lambda s, a: s.get("state") == "IDLE" and a.get("online")
                 and s.get("localization_score", 0) > 0.3, 240)
    rec = msgpack.unpackb(Path(args.map_from).read_bytes(), raw=False)["body"]
    api.call("POST", "/maps/import", {
        "map_id": "hall", "name": "hall", "resolution_m": rec["resolution_m"], "origin_x": rec["origin"]["x"],
        "origin_y": rec["origin"]["y"], "image_base64": base64.b64encode(rec["image_png"]).decode()}, ok=(201,))
    saved = api.call("PUT", "/route-graphs/hall", {"doc": graph_doc(), "base_version": latest(api, "route-graphs/hall")})
    out = api.call("POST", "/route-graphs/hall/publish", {"agv_ids": [1, 2], "version": saved["version"],
                                                          "activate": True})
    assert all(r["ok"] for r in out["results"].values()), out
    api.call("PUT", "/fleet/roster", {"agv_ids": [1, 2]})

    step(f"slow rule: person anywhere within 20 m -> {SLOW_M_S} m/s")
    rules = [{"name": "person-slow", "class_name": "person", "zone": "any", "within_m": 20, "action": "slow",
              "speed_m_s": SLOW_M_S}]
    r = api.call("PUT", "/fleet/detection-rules", {"rules": rules})
    print(f"  published v{r['detection_rules']['version']}: {[(i, x['ok']) for i, x in r['results'].items()]}")
    assert all(x["ok"] for x in r["results"].values())
    assert api.command(1, "enable_motion")["ok"]
    api.wait(1, "motion enabled", lambda s, _: s.get("motion_enabled"), 10)
    assert api.command(1, "goto_node", node_id="K")["ok"]  # A -> P -> K, 9.5 m, lane speed 0.5
    t0, vmax = time.monotonic(), 0.0
    while time.monotonic() - t0 < 15:
        vmax = max(vmax, speed(api.agv(1)["status"]))
        time.sleep(0.3)
    print(f"  max speed over 15 s: {vmax:.3f} m/s")
    assert 0.02 < vmax <= SLOW_M_S + 0.03

    step("stop rule: person anywhere within 20 m -> stop (and continue by itself when the rule is gone)")
    rules = [{"name": "person-stop", "class_name": "person", "zone": "any", "within_m": 20, "action": "stop"}]
    api.call("PUT", "/fleet/detection-rules", {"rules": rules})
    time.sleep(4)
    s1 = api.agv(1)["status"]
    time.sleep(3)
    s2 = api.agv(1)["status"]
    moved = math.hypot(s2["pose"]["x"] - s1["pose"]["x"], s2["pose"]["y"] - s1["pose"]["y"])
    alarms = [a["code"] for a in api.call("GET", "/alarms?active=true&agv_id=1")]
    print(f"  held: moved {moved:.3f} m in 3 s, state {s2['state']}, mission {s2['mission']['state']}, alarms {alarms}")
    assert moved < 0.05 and s2["state"] == "RUNNING_MISSION" and s2["mission"]["state"] == "waiting"
    assert "DETECTION-STOP" in alarms
    api.call("PUT", "/fleet/detection-rules", {"rules": []})
    a = api.wait(1, "arrived at K", lambda s, _: s.get("state") == "IDLE", 120)
    s = a["status"]
    print(f"  rules removed: arrived {math.hypot(s['pose']['x'] - 12.5, s['pose']['y'] - 3.0):.2f} m from K")
    assert math.hypot(s["pose"]["x"] - 12.5, s["pose"]["y"] - 3.0) < 0.3
    events = [e["message"] for e in api.call("GET", "/events?agv_id=1&limit=200")]
    assert any("rule person-slow active" in e for e in events) and any("rule person-stop active" in e for e in events)
    print("ALL STEPS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
