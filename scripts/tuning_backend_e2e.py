"""P3.6 flow through the real PC backend: calibration wizards on a simulated AGV with known sensor errors, parameter
versions, live apply, rollback, and (second run) restart-time apply.

  .\\scripts\\robot.ps1 sim-serve -StartPose "11,3,0" `
      -SimArgs "sim_encoder_scale:=1.05 sim_gyro_bias_rad_s:=0.01 sim_lidar_yaw_error_rad:=0.035"   # terminal 1
  $env:FCS_ZENOH_CONNECT = "tcp/127.0.0.1:7448"; .\\scripts\\backend.ps1                          # terminal 2
  .\\.venv\\Scripts\\python.exe scripts\\tuning_backend_e2e.py --data server\\data                       # terminal 3
  # then restart terminal 1 (same arguments) and run:  ... tuning_backend_e2e.py --after-restart

The AGV starts 4.0 m in front of the hall's partition wall (x = 15). The wizards must find the simulated errors:
gyro bias 0.01 rad/s, encoder scale 1.05 (odometry scales 1/1.05) and LiDAR yaw error 0.035 rad. REST only.
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path
from typing import Any

from agent_backend_e2e import Api, step

WALL_M = 4.0  # start pose (11, 3, 0) to the partition at x = 15
GYRO_BIAS = 0.01
ENCODER = 1.05
LIDAR_YAW_ERR = 0.035


class Wizard:
    def __init__(self, api: Api, agv: int, session: str) -> None:
        self.api, self.agv, self.session = api, agv, session

    def call(self, action: str, **kw: Any) -> dict[str, Any]:
        r = self.api.call("POST", f"/agvs/{self.agv}/calibration",
                          {"action": action, "session_id": self.session, **kw})
        if not r["ok"]:
            raise AssertionError(f"{action}: {r['message']}")
        return r["data"].get("calibration") or {}

    def run(self, procedure: str, start: dict[str, float] | None = None, end: dict[str, float] | None = None,
            timeout: float = 120.0) -> dict[str, Any]:
        self.call("start", procedure=procedure, inputs=start or {})
        st = self.call("next")
        deadline = time.monotonic() + timeout
        while st.get("phase") == "running" and time.monotonic() < deadline:
            time.sleep(0.25)  # the polls are the keepalive
            st = self.call("status")
        if st.get("phase") == "input":
            st = self.call("input", inputs=end or {})
        if st.get("phase") != "done":
            raise AssertionError(f"{procedure}: {st.get('phase')} - {st.get('message')}")
        print(f"  {procedure}: {st['message']}")
        return st


def save(api: Api, agv: int, values: dict[str, float], note: str) -> dict[str, Any]:
    cur = api.call("GET", f"/agvs/{agv}/params")
    base = (cur["params"] or {}).get("params_version", 0)
    out = api.call("PUT", f"/agvs/{agv}/params", {"values": values, "note": note, "base_version": base})
    assert out["results"][str(agv)]["ok"], out
    print(f"  saved v{out['params']['params_version']}: live {out['live']}, after restart {out['restart']}")
    return out  # type: ignore[no-any-return]


def login(api: Api, data: str) -> None:
    text = (Path(data) / "initial_admin_password.txt").read_text()
    password = next(ln.split(":", 1)[1].strip() for ln in text.splitlines() if ln.lower().startswith("password:"))
    api.token = api.call("POST", "/auth/login", {"username": "admin", "password": password})["access_token"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8470")
    ap.add_argument("--data", default="server/data")
    ap.add_argument("--after-restart", action="store_true", help="check the restart-time parameters only")
    args = ap.parse_args()
    api = Api(args.url)
    login(api, args.data)
    agv = 1

    step("AGV online and idle")
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline and not api.call("GET", f"/agvs/{agv}", ok=(200, 404)).get("agv_id"):
        time.sleep(2)
    api.wait(agv, "IDLE", lambda s, a: s.get("state") == "IDLE" and a.get("online"), 240)
    # The mock cameras always see a person: detection rules left from other runs would hold the wizard motion.
    api.call("PUT", "/fleet/detection-rules", {"rules": []})
    assert api.command(agv, "enable_motion")["ok"]
    api.wait(agv, "motion enabled", lambda s, _: s.get("motion_enabled"), 10)
    session = api.call("POST", f"/agvs/{agv}/control")["session_id"]
    wiz = Wizard(api, agv, session)
    try:
        if args.after_restart:
            step("after restart: the stored LiDAR yaw is in the robot description now")
            cur = api.call("GET", f"/agvs/{agv}/params")
            print(f"  PC v{cur['params']['params_version']}, AGV v{cur['agv_version']}")
            st = wiz.run("lidar_offset", {"wall_distance_m": WALL_M})
            assert abs(st["result"]["wall_angle_deg"]) < 0.2, st["result"]
            print("ALL STEPS PASSED")
            return 0

        step("LiDAR mounting against the wall 4.0 m ahead")
        stored = (api.call("GET", f"/agvs/{agv}/params")["params"] or {}).get("values", {})
        belief = stored.get("lidar.yaw_rad", math.pi)  # what the robot description holds since the last start
        expect_deg = math.degrees(math.remainder(belief - (math.pi + LIDAR_YAW_ERR), 2 * math.pi))
        lidar = wiz.run("lidar_offset", {"wall_distance_m": WALL_M})
        assert lidar["result"]["wall_angle_deg"] == pytest_approx(expect_deg, 0.15), (expect_deg, lidar["result"])
        assert abs(lidar["proposal"]["lidar.x_m"]) < 0.03

        step("IMU gyro bias")
        imu = wiz.run("imu_bias", timeout=30)
        assert imu["proposal"]["imu.gyro_bias_z_rad_s"] == pytest_approx(GYRO_BIAS, 0.0015), imu["proposal"]
        v1 = save(api, agv, {**stored, **imu["proposal"], **lidar["proposal"]}, "IMU bias + LiDAR mounting (wizards)")

        step("odometry distance (1.5 m, LiDAR reference)")
        lin = wiz.run("odometry_linear", {"distance_m": 1.5})
        assert lin["proposal"]["odometry.linear_scale"] == pytest_approx(1 / ENCODER, 0.01), lin["result"]

        step("odometry rotation (gyro reference, bias already corrected live)")
        ang = wiz.run("odometry_angular", timeout=90)
        assert ang["proposal"]["odometry.angular_scale"] == pytest_approx(1 / ENCODER, 0.01), ang["result"]
        cur = api.call("GET", f"/agvs/{agv}/params")["params"]["values"]
        v2 = save(api, agv, {**cur, **lin["proposal"], **ang["proposal"]}, "odometry scales (wizards)")
        assert set(v2["live"]) == {"odometry.linear_scale", "odometry.angular_scale"}

        step("odometry distance again (1.0 m): the live scale must make it right now")
        again = wiz.run("odometry_linear", {"distance_m": 1.0})
        print(f"  ratio now {again['result']['ratio']:.4f}")
        assert abs(again["result"]["ratio"] - 1.0) < 0.01

        step("hub motor step response")
        motor = wiz.run("motor_step", {"step_m_s": 0.15, "duration_s": 1.0})
        assert motor["result"]["rise_time_s"] < 1.0 and len(motor["series"]["measured_m_s"]) > 20

        step("steering zero (creep + measurements)")
        steer = wiz.run("steering_zero", end={"left_deg": 1.0, "right_deg": -2.0})
        assert steer["proposal"] == {"steering.home_offset_left_deg": -1.0, "steering.home_offset_right_deg": 2.0}

        step("rear camera intrinsics (synthetic checkerboard, true fx 1000 px)")
        wiz.call("start", procedure="camera_intrinsics", inputs={"camera": 1})
        st: dict[str, Any] = {}
        for _ in range(12):
            st = wiz.call("next")
            while st.get("phase") == "running":
                time.sleep(0.25)
                st = wiz.call("status")
            if st["phase"] == "input":
                break
        assert st["phase"] == "input", st
        st = wiz.call("input", inputs={"solve": 1})
        while st.get("phase") == "running":
            time.sleep(0.25)
            st = wiz.call("status")
        assert st["phase"] == "done", st
        print(f"  camera: {st['message']}")
        assert st["proposal"]["camera.rear.fx"] == pytest_approx(1000.0, 15.0)
        cur = api.call("GET", f"/agvs/{agv}/params")["params"]["values"]
        save(api, agv, {**cur, **st["proposal"]}, "rear camera intrinsics")

        odo_version = v2["params"]["params_version"]
        step(f"roll back to v{odo_version} (odometry kept, camera intrinsics undone)")
        rb = api.call("POST", f"/agvs/{agv}/params/rollback", {"version": odo_version})
        assert rb["results"][str(agv)]["ok"] and rb["params"]["based_on"] == odo_version
        print(f"  v{rb['params']['params_version']}: live {rb['live']}")
        assert set(rb["live"]) == {"camera.rear.fx", "camera.rear.fy", "camera.rear.cx", "camera.rear.cy",
                                   "camera.rear.k1", "camera.rear.k2"}, rb["live"]
        first = v1["params"]["params_version"]
        vers = [v["version"] for v in api.call("GET", f"/agvs/{agv}/params/versions")]
        assert vers[-4:] == [first, first + 1, first + 2, first + 3], vers
        assert api.call("GET", f"/agvs/{agv}/params")["agv_version"] == rb["params"]["params_version"]
    finally:
        api.call("DELETE", f"/agvs/{agv}/control", ok=(200, 204, 404, 409))

    actions = {a["action"] for a in api.call("GET", "/audit?limit=500")}
    assert {"set_params", "rollback_params", "publish_params", "calibrate"} <= actions, actions
    events = [e["message"] for e in api.call("GET", f"/events?agv_id={agv}&limit=300")]
    assert any(f"parameters v{odo_version}: 2 applied now" in e for e in events), events[:20]
    print("ALL STEPS PASSED")
    return 0


def pytest_approx(expected: float, tol: float) -> Any:
    class _Approx:
        def __eq__(self, other: object) -> bool:
            return isinstance(other, int | float) and abs(other - expected) <= tol

        def __repr__(self) -> str:
            return f"{expected} ± {tol}"

    return _Approx()


if __name__ == "__main__":
    sys.exit(main())
