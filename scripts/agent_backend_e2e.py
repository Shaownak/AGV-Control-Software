"""Phase 1 flow through the real PC backend against an AGV that runs the full ROS stack + agv_agent.

  .\\scripts\\robot.ps1 sim-serve                                   # terminal 1: simulated AGV in Docker
  $env:FCS_ZENOH_CONNECT = "tcp/127.0.0.1:7448"; .\\scripts\\backend.ps1   # terminal 2: backend
  .\\.venv\\Scripts\\python.exe scripts\\agent_backend_e2e.py --data server\\data   # terminal 3

Uses only the REST API (what the UI uses): login, AGV list, start SLAM, enable, navigation goal, stop SLAM (map
downloaded to the PC), goal on the saved map, STOP ALL, release, audit. Stdlib only. Exit code 0 = passed.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


class Api:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/") + "/api/v1"
        self.token = ""

    def call(self, method: str, path: str, body: Any = None, ok: tuple[int, ...] = (200,)) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                status, raw = resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            status, raw = exc.code, exc.read()
        if status not in ok:
            raise AssertionError(f"{method} {path} -> {status}: {raw[:300]!r}")
        return json.loads(raw) if raw else None

    def agv(self, agv_id: int) -> dict[str, Any]:
        return self.call("GET", f"/agvs/{agv_id}")  # type: ignore[no-any-return]

    def wait(self, agv_id: int, what: str, cond: Any, timeout: float) -> dict[str, Any]:
        end = time.monotonic() + timeout
        last: dict[str, Any] = {}
        while time.monotonic() < end:
            last = self.agv(agv_id)
            if cond(last.get("status") or {}, last):
                return last
            time.sleep(0.3)
        raise AssertionError(f"timeout waiting for {what}; last: {json.dumps(last.get('status'))[:300]}")

    def command(self, agv_id: int, command: str, ok: tuple[int, ...] = (200,), **params: Any) -> Any:
        return self.call("POST", f"/agvs/{agv_id}/commands", {"command": command, "params": params}, ok)


def step(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def drive(api: Api, agv: int, x: float, y: float) -> None:
    t0 = time.monotonic()
    out = api.call("POST", f"/agvs/{agv}/goal", {"x": x, "y": y, "theta": 0.0})
    assert out["reply"]["ok"], out
    for w in out.get("warnings", []):
        print(f"  warning: {w}")
    time.sleep(1.5)  # a short goal may finish before the first poll; judge by the final pose
    a = api.wait(agv, "goal done", lambda s, _: s.get("state") != "RUNNING_MISSION", 180)
    s = a["status"]
    err = math.hypot(s["pose"]["x"] - x, s["pose"]["y"] - y)
    print(f"  goal ({x}, {y}): {s['state']} after {time.monotonic() - t0:.0f} s, pose error {err:.2f} m")
    assert s["state"] == "IDLE" and err < 0.3


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8470")
    ap.add_argument("--data", default="server/data", help="backend data dir (initial admin password)")
    ap.add_argument("--agv", type=int, default=1)
    ap.add_argument("--map-id", default="hall_e2e")
    args = ap.parse_args()
    api, agv = Api(args.url), args.agv
    text = (Path(args.data) / "initial_admin_password.txt").read_text()
    password = next(ln.split(":", 1)[1].strip() for ln in text.splitlines() if ln.lower().startswith("password:"))
    api.token = api.call("POST", "/auth/login", {"username": "admin", "password": password})["access_token"]

    step("AGV online and IDLE (real ROS stack behind the fleet API)")
    a = api.wait(agv, "IDLE", lambda s, a: s.get("state") == "IDLE" and a.get("online"), 180)
    print(f"  {a.get('name')} simulated={a.get('info', {}).get('simulated')} sw={a.get('info', {}).get('sw_version')}")

    step("start SLAM from the PC, enable motion, drive a goal")
    api.wait(agv, "IDLE", lambda s, _: s.get("state") == "IDLE", 120)
    started = api.call("POST", f"/agvs/{agv}/mapping/start", ok=(200, 409))
    print(f"  {started.get('message') or started.get('detail')}")
    time.sleep(25)
    assert api.command(agv, "enable_motion")["ok"]
    api.wait(agv, "motion enabled", lambda s, _: s.get("motion_enabled"), 10)
    drive(api, agv, 3.0, 1.0)

    step(f"stop SLAM: map '{args.map_id}' saved on the AGV and downloaded to the PC")
    res = api.call("POST", f"/agvs/{agv}/mapping/stop", {"map_id": args.map_id, "name": "e2e"})
    print(f"  {json.dumps(res)[:200]}")
    m = api.call("GET", f"/maps/{args.map_id}")
    print(f"  PC map {m.get('map_id')} v{m.get('version')} {m.get('width')}x{m.get('height')} px")
    api.wait(agv, "localized", lambda s, _: s.get("map_id") == args.map_id and s.get("localization_score", 0) > 0.3,
             120)
    time.sleep(10)  # Nav2 back up after the switch to localization
    api.command(agv, "enable_motion")
    api.wait(agv, "motion enabled", lambda s, _: s.get("motion_enabled"), 10)

    step("goal on the saved map (backend checks it against the PC copy)")
    drive(api, agv, 1.0, 0.0)

    step("STOP ALL from the PC latches; engineer release; motion stays off")
    api.call("POST", "/fleet/stop-all", {"reason": "e2e"})
    api.wait(agv, "ESTOP", lambda s, _: s.get("state") == "ESTOP" and s.get("estop_latched"), 10)
    assert api.command(agv, "release_estop")["ok"]
    a = api.wait(agv, "IDLE", lambda s, _: s.get("state") == "IDLE", 10)
    assert not a["status"]["motion_enabled"]

    audit = api.call("GET", "/audit")
    items = audit if isinstance(audit, list) else audit.get("items", [])
    print(f"  audit entries: {len(items)}")
    assert items
    print("ALL STEPS PASSED")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as exc:
        print(f"FAILED: {exc}")
        sys.exit(1)
