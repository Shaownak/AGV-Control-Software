"""Calibration wizards (P3.6) against a tiny simulated robot with known errors, and their rules in the agent core
(control lock, role, keepalive, limits), plus applying published parameter sets."""

import math
from pathlib import Path

import pytest
from fleet_api.models import AgvState, CommandName, ConfigKind, ConfigOp, ConfigRequest, Role
from fleet_api.params import ParamSet
from test_core import Rig

from agv_agent.calibration import CalibParams, CalibrationError, Session, fit_line, step_metrics
from agv_agent.robot import CameraReply

WALL_X = 5.0


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    r = Rig(tmp_path)
    r.tick()
    assert r.core.state is AgvState.IDLE
    return r


class World:
    """Integrates the commanded velocity (truth); odometry reads it with an encoder error, the gyro with a bias."""

    def __init__(self, rig: Rig, encoder: float = 1.0, gyro_bias: float = 0.0, lidar_yaw_err: float = 0.0) -> None:
        self.rig, self.encoder, self.gyro_bias, self.lidar_yaw_err = rig, encoder, gyro_bias, lidar_yaw_err
        self.x = self.y = self.yaw = 0.0
        self.ox = self.oy = self.oyaw = 0.0

    def step(self, dt: float = 0.05) -> None:
        vx, _, wz = self.rig.robot.teleop
        self.yaw += wz * dt
        self.x += vx * math.cos(self.yaw) * dt
        self.y += vx * math.sin(self.yaw) * dt
        self.oyaw += wz * self.encoder * dt
        self.ox += vx * self.encoder * math.cos(self.oyaw) * dt
        self.oy += vx * self.encoder * math.sin(self.oyaw) * dt
        v = self.rig.robot.view
        v.odom_pose = (self.ox, self.oy, math.remainder(self.oyaw, 2 * math.pi))
        v.odom_velocity = (vx * self.encoder, 0.0, wz * self.encoder)
        v.gyro_z_rad_s = wz + self.gyro_bias
        # wall at x = WALL_X ahead of the start, seen through a LiDAR mounted lidar_yaw_err off its believed yaw
        d = WALL_X - self.x
        pts = [(d, y / 20.0) for y in range(-20, 21)]
        c, s = math.cos(-self.lidar_yaw_err), math.sin(-self.lidar_yaw_err)
        self.rig.robot.scan = [(x * c - y * s, x * s + y * c) for x, y in pts]


def run(rig: Rig, world: World, session: str, seconds: float) -> dict:  # type: ignore[type-arg]
    status: dict = {}  # type: ignore[type-arg]
    for _ in range(round(seconds / 0.05)):
        world.step()
        rig.tick()
        status = rig.cmd(CommandName.CALIBRATE, action="status", session_id=session).data["calibration"]
        if status["phase"] not in ("running",):
            break
    return status


def manual(rig: Rig, session: str = "s1") -> None:
    assert rig.cmd(CommandName.ENABLE_MOTION).ok
    assert rig.cmd(CommandName.ACQUIRE_CONTROL, session_id=session).ok
    rig.tick()
    assert rig.core.state is AgvState.MANUAL


def cal(rig: Rig, action: str, session: str = "s1", **kw: object):  # type: ignore[no-untyped-def]
    return rig.cmd(CommandName.CALIBRATE, action=action, session_id=session, **kw)


def test_needs_control_lock_and_engineer(rig: Rig) -> None:
    assert not cal(rig, "start", procedure="imu_bias").ok  # not in manual control
    manual(rig)
    assert not cal(rig, "start", session="other", procedure="imu_bias").ok  # not the holder
    assert not rig.cmd(CommandName.CALIBRATE, Role.OPERATOR, action="start", session_id="s1",
                       procedure="imu_bias").ok
    r = cal(rig, "start", procedure="nope")
    assert not r.ok and "unknown procedure" in r.message
    assert cal(rig, "start", procedure="imu_bias").ok
    assert cal(rig, "start", procedure="odometry_linear", inputs={"distance_m": 1.0}).ok  # not run yet: replaced
    assert cal(rig, "next").ok
    assert not cal(rig, "start", procedure="imu_bias").ok  # one at a time once it runs
    rig.events()
    for _ in range(3):
        assert cal(rig, "status").ok
    assert rig.events() == []  # status polls are not events (not audited)


def test_imu_bias_finds_the_offset(rig: Rig) -> None:
    w = World(rig, gyro_bias=0.012)
    manual(rig)
    assert cal(rig, "start", procedure="imu_bias").ok
    assert cal(rig, "next").ok
    st = run(rig, w, "s1", 12.0)
    assert st["phase"] == "done", st["message"]
    assert st["proposal"]["imu.gyro_bias_z_rad_s"] == pytest.approx(0.012, abs=1e-6)
    assert len(st["series"]["gyro_z_rad_s"]) > 100
    assert rig.robot.teleop == (0.0, 0.0, 0.0)


def test_odometry_linear_uses_lidar_or_tape_and_respects_limits(rig: Rig) -> None:
    w = World(rig, encoder=1.05)
    manual(rig)
    assert cal(rig, "start", procedure="odometry_linear", inputs={"distance_m": 2.0}).ok
    assert cal(rig, "next").ok
    vmax = 0.0
    for _ in range(600):
        w.step()
        rig.tick()
        vmax = max(vmax, rig.robot.teleop[0])
        st = cal(rig, "status").data["calibration"]
        if st["phase"] != "running":
            break
    assert st["phase"] == "input", st["message"]
    assert vmax <= CalibParams().max_speed_m_s + 1e-9
    assert st["result"]["odometry_m"] == pytest.approx(2.0, abs=0.02)
    assert st["result"]["lidar_m"] == pytest.approx(2.0 / 1.05, abs=0.02)
    r = cal(rig, "input", inputs={})  # accept the LiDAR reference
    assert r.ok and r.data["calibration"]["phase"] == "done"
    assert r.data["calibration"]["proposal"]["odometry.linear_scale"] == pytest.approx(1 / 1.05, abs=0.005)
    assert cal(rig, "start", procedure="odometry_linear").ok  # a finished wizard can be restarted
    assert cal(rig, "next").ok
    st = run(rig, w, "s1", 30.0)
    r = cal(rig, "input", inputs={"measured_m": 1.9})  # tape wins over the LiDAR
    assert r.data["calibration"]["proposal"]["odometry.linear_scale"] == pytest.approx(
        1.9 / st["result"]["odometry_m"], abs=1e-4)


def test_odometry_angular_against_the_gyro(rig: Rig) -> None:
    w = World(rig, encoder=0.97)
    manual(rig)
    assert cal(rig, "start", procedure="odometry_angular").ok
    assert cal(rig, "next").ok
    st = run(rig, w, "s1", 60.0)
    assert st["phase"] == "done", st["message"]
    assert st["result"]["gyro_deg"] == pytest.approx(360.0, abs=1.5)
    assert st["proposal"]["odometry.angular_scale"] == pytest.approx(1 / 0.97, abs=0.005)


def test_lidar_offset_from_a_wall() -> None:
    _, dist, rms = fit_line([(2.0 + 0.1 * y * math.sin(0.05), y * 0.1) for y in range(-10, 11)])
    assert dist == pytest.approx(2.0, abs=0.01) and rms < 1e-6
    with pytest.raises(CalibrationError):
        fit_line([(1.0, 0.0)])


def test_lidar_wizard_proposes_yaw_and_x(rig: Rig) -> None:
    w = World(rig, lidar_yaw_err=math.radians(2.0))
    manual(rig)
    assert not cal(rig, "start", procedure="lidar_offset", inputs={"wall_distance_m": 99}).ok  # range check
    assert cal(rig, "start", procedure="lidar_offset", inputs={"wall_distance_m": 5.05}).ok
    assert cal(rig, "next").ok
    st = run(rig, w, "s1", 3.0)
    assert st["phase"] == "done", st["message"]
    assert st["result"]["wall_angle_deg"] == pytest.approx(-2.0, abs=0.05)
    assert st["proposal"]["lidar.yaw_rad"] == pytest.approx(math.remainder(math.pi + math.radians(2.0), 2 * math.pi),
                                                            abs=1e-3)
    assert st["proposal"]["lidar.x_m"] == pytest.approx(0.05, abs=0.01)
    assert st["points"] and len(st["line"]) == 2


def test_steering_zero_creeps_then_takes_measurements(rig: Rig) -> None:
    w = World(rig)
    manual(rig)
    assert cal(rig, "start", procedure="steering_zero").ok
    assert cal(rig, "next").ok
    st = run(rig, w, "s1", 10.0)
    assert st["phase"] == "input" and 0.04 < w.x < 0.08
    r = cal(rig, "input", inputs={"left_deg": 1.5})
    assert r.ok and r.data["calibration"]["phase"] == "input"  # right wheel missing
    r = cal(rig, "input", inputs={"left_deg": 1.5, "right_deg": -0.5, "stop_min_deg": -100, "stop_max_deg": 95})
    p = r.data["calibration"]["proposal"]
    assert p == {"steering.home_offset_left_deg": -1.5, "steering.home_offset_right_deg": 0.5,
                 "steering.min_deg": -95.0, "steering.max_deg": 90.0}


def test_motor_step_metrics() -> None:
    series = [(t / 20, min(0.2, 0.2 * t / 20 / 0.5)) for t in range(60)]
    m = step_metrics(series, 0.2, 0.0, 2.0)
    assert m["rise_time_s"] == pytest.approx(0.4, abs=0.06) and m["overshoot_pct"] == 0
    assert m["steady_error_pct"] == pytest.approx(0.0, abs=1e-6)


def test_motor_step_runs_and_reports(rig: Rig) -> None:
    w = World(rig)
    manual(rig)
    assert cal(rig, "start", procedure="motor_step", inputs={"step_m_s": 0.2, "duration_s": 1.0}).ok
    assert cal(rig, "next").ok
    st = run(rig, w, "s1", 5.0)
    assert st["phase"] == "done", st["message"]
    assert {"rise_time_s", "overshoot_pct", "steady_error_pct", "kp"} <= set(st["result"])


def test_camera_intrinsics_round_trip(rig: Rig) -> None:
    manual(rig)
    assert cal(rig, "start", procedure="camera_intrinsics", inputs={"camera": 1}).ok
    assert rig.robot.camera_ops == [("rear", "reset")]
    assert not cal(rig, "input", inputs={"solve": 1}).ok  # no views yet
    for i in range(1, 9):
        assert cal(rig, "next").ok
        rig.robot.view.camera_calib["rear"] = CameraReply(i, "capture", True,
                                                          {"message": f"view {i} added", "views": i, "needed": 8})
        rig.tick()
    st = cal(rig, "status").data["calibration"]
    assert st["phase"] == "input" and st["result"]["views"] == 8
    assert cal(rig, "input", inputs={"solve": 1}).ok
    rig.robot.view.camera_calib["rear"] = CameraReply(9, "solve", True, {
        "fx": 1000.0, "fy": 1001.0, "cx": 640.0, "cy": 360.0, "k1": -0.1, "k2": 0.01, "rms_px": 0.2})
    rig.tick()
    st = cal(rig, "status").data["calibration"]
    assert st["phase"] == "done" and st["proposal"]["camera.rear.fx"] == 1000.0


def test_keepalive_and_leaving_manual_stop_wizard_motion(rig: Rig) -> None:
    w = World(rig)
    manual(rig)
    assert cal(rig, "start", procedure="odometry_linear").ok
    assert cal(rig, "next").ok
    for _ in range(20):
        w.step()
        rig.tick()
        cal(rig, "status")
    assert rig.robot.teleop[0] > 0
    rig.tick(1.5)  # no more polls
    assert rig.robot.teleop == (0.0, 0.0, 0.0)
    assert cal(rig, "status").data["calibration"]["phase"] == "cancelled"
    assert cal(rig, "start", procedure="odometry_linear").ok
    assert cal(rig, "next").ok
    w.step()
    rig.tick()
    assert rig.cmd(CommandName.SOFT_ESTOP).ok
    rig.tick()
    assert rig.robot.teleop == (0.0, 0.0, 0.0)
    st = cal(rig, "status").data["calibration"]
    assert st is None or st["phase"] == "cancelled"


def test_session_rejects_bad_inputs() -> None:
    with pytest.raises(CalibrationError):
        Session.start("s", "odometry_linear", {"distance_m": 50.0}, {}, CalibParams(), lambda c, o: (True, ""), 0.0)
    with pytest.raises(CalibrationError):
        Session.start("s", "imu_bias", {"bogus": 1.0}, {}, CalibParams(), lambda c, o: (True, ""), 0.0)


def put_params(rig: Rig, version: int, values: dict[str, float]):  # type: ignore[no-untyped-def]
    body = ParamSet(params_version=version, values=values).to_doc()
    return rig.core.handle_config(ConfigRequest(op=ConfigOp.PUT, kind=ConfigKind.PARAMS, doc_id="tuning",
                                                version=version, body=body, user="erik", role=Role.ENGINEER), rig.t)


def test_published_params_apply_live_and_survive_restart(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.tick()
    r = put_params(rig, 1, {"odometry.linear_scale": 0.95, "lidar.yaw_rad": 3.1, "camera.front.fx": 640.0})
    assert r.ok and r.doc_id == "tuning" and r.version == 1
    assert rig.robot.params == {"odom_linear_scale": 0.95}  # only live base parameters go to the node
    assert rig.core.rules.cameras["front"].hfov_rad == pytest.approx(math.pi / 2, abs=1e-6)
    ev = " ".join(rig.events())
    assert "parameters v1: 2 applied now, 1 after restart (lidar.yaw_rad)" in ev
    values = {"odometry.linear_scale": 0.95, "lidar.yaw_rad": 3.1, "camera.front.fx": 640.0}
    assert put_params(rig, 2, values).ok and rig.robot.called("apply_params") == 1  # nothing changed: no call
    assert not put_params(rig, 1, {}).ok  # versions only increase
    bad = rig.core.handle_config(ConfigRequest(op=ConfigOp.PUT, kind=ConfigKind.PARAMS, doc_id="tuning", version=2,
                                               body={"params_version": 2, "values": {"drive.track_m": 9}},
                                               user="erik", role=Role.ENGINEER), rig.t)
    assert not bad.ok
    again = Rig(tmp_path)  # restart: the stored set is active again (the launch file passed it to the nodes)
    assert again.core.tuning is not None and again.core.tuning.params_version == 2
    assert again.core.tuning_values()["odometry.linear_scale"] == 0.95
    assert again.core.rules.cameras["front"].hfov_rad == pytest.approx(math.pi / 2, abs=1e-6)
