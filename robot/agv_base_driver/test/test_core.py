import math

import pytest
from fleet_api.limits import SafetyLimits

from agv_base_driver.core import CoreParams, DriverCore, Source
from agv_base_driver.odometry import Odometry
from agv_base_driver.swerve import ModuleState, SwerveGeometry

DT = 0.02


def drive(core: DriverCore, t: float, seconds: float, cmd: tuple[float, float, float] | None,
          source: Source = Source.AUTO, steer: tuple[float, float] | None = None, allowed: bool = True):
    out = None
    for _ in range(round(seconds / DT)):
        t += DT
        if cmd is not None:
            core.command(*cmd, source, t)
        measured = steer if steer is not None else (core._steer or (0.0, 0.0))  # ideal steering by default
        out = core.update(t, measured, allowed)
    return t, out


def test_ramps_with_accel_limit_and_caps_speed() -> None:
    core = DriverCore()
    t, out = drive(core, 0.0, 0.5, (2.0, 0.0, 0.0))
    assert out.body_cmd[0] == pytest.approx(0.44 * 0.5, abs=0.02)  # 0.44 m/s^2 for 0.5 s
    t, out = drive(core, t, 3.0, (2.0, 0.0, 0.0))
    assert out.body_cmd[0] == pytest.approx(0.5)  # never above max_speed_m_s
    assert max(abs(s) for s in out.wheel_speed_m_s) <= 0.5 + 1e-9


def test_manual_mode_uses_manual_speed_limit() -> None:
    core = DriverCore()
    _, out = drive(core, 0.0, 3.0, (1.0, 0.0, 0.0), Source.MANUAL)
    assert out.body_cmd[0] == pytest.approx(0.3)
    assert out.source is Source.MANUAL


def test_no_wheel_exceeds_limit_when_turning() -> None:
    core = DriverCore()
    _, out = drive(core, 0.0, 5.0, (0.5, 0.0, 1.0))
    assert max(abs(s) for s in out.wheel_speed_m_s) == pytest.approx(0.5, abs=1e-6)


@pytest.mark.parametrize(("source", "timeout"), [(Source.MANUAL, 0.3), (Source.AUTO, 0.5)])
def test_command_timeout_zeroes_wheels(source: Source, timeout: float) -> None:
    core = DriverCore()
    t, out = drive(core, 0.0, 2.0, (0.2, 0.0, 0.0), source)
    assert out.wheel_speed_m_s[0] > 0.1
    t, out = drive(core, t, timeout - 0.04, None)
    assert out.wheel_speed_m_s[0] > 0.1  # still inside the timeout
    t, out = drive(core, t, 0.06, None)
    assert out.wheel_speed_m_s == (0.0, 0.0) and out.source is Source.NONE
    # a new command ramps up again from zero, no jump
    _, out = drive(core, t, DT, (0.2, 0.0, 0.0), source)
    assert out.body_cmd[0] <= 0.44 * DT + 1e-9


def test_manual_overrides_auto_while_fresh() -> None:
    core = DriverCore()
    t = 0.0
    for _ in range(100):
        t += DT
        core.command(0.4, 0.0, 0.0, Source.AUTO, t)
        core.command(0.0, 0.1, 0.0, Source.MANUAL, t)
        out = core.update(t, core._steer or (0.0, 0.0), True)
    assert out.source is Source.MANUAL and out.body_cmd[1] > 0.05 and abs(out.body_cmd[0]) < 1e-9


def test_not_allowed_zeroes_and_resets_ramp() -> None:
    core = DriverCore()
    t, _ = drive(core, 0.0, 2.0, (0.4, 0.0, 0.0))
    t, out = drive(core, t, DT, (0.4, 0.0, 0.0), allowed=False)
    assert out.wheel_speed_m_s == (0.0, 0.0)
    _, out = drive(core, t, DT, (0.4, 0.0, 0.0))
    assert out.body_cmd[0] <= 0.44 * DT + 1e-9


def test_misaligned_wheels_do_not_drive() -> None:
    core = DriverCore()
    # Command sideways motion while the measured steering is still straight ahead.
    _, out = drive(core, 0.0, 1.0, (0.0, 0.3, 0.0), steer=(0.0, 0.0))
    assert out.steer_target_rad[0] == pytest.approx(math.pi / 2)
    assert out.wheel_speed_m_s == (0.0, 0.0) and out.alignment == 0.0
    # Halfway there: reduced speed in the commanded direction only.
    _, out = drive(core, 0.0, 1.0, (0.0, 0.3, 0.0), steer=(math.pi / 3, math.pi / 3))
    assert 0 < out.alignment < 1


def test_garbage_command_stops() -> None:
    core = DriverCore()
    t, _ = drive(core, 0.0, 1.0, (0.3, 0.0, 0.0))
    _, out = drive(core, t, 1.0, (float("nan"), 0.0, 0.0))
    assert abs(out.body_cmd[0]) < 1e-9


def test_lower_site_limits_respected() -> None:
    core = DriverCore(CoreParams(limits=SafetyLimits(max_speed_m_s=0.2, manual_max_speed_m_s=0.1)))
    _, out = drive(core, 0.0, 3.0, (1.0, 1.0, 0.0))
    assert math.hypot(out.body_cmd[0], out.body_cmd[1]) == pytest.approx(0.2)


def test_odometry_straight_and_spin() -> None:
    g = SwerveGeometry()
    odo = Odometry(g)
    for _ in range(100):
        s = odo.update((ModuleState(0.0, 0.2), ModuleState(0.0, 0.2)), 0.02)
    assert s.x_m == pytest.approx(0.4) and s.y_m == pytest.approx(0.0) and s.vx_m_s == pytest.approx(0.2)
    odo.reset()
    yl, _ = g.module_y
    v = 0.5 * yl  # wz = 0.5 rad/s: left wheel goes backward (vx_i = -wz*y_i)
    for _ in range(100):
        s = odo.update((ModuleState(0.0, -v), ModuleState(0.0, v)), 0.02)
    assert s.yaw_rad == pytest.approx(1.0) and math.hypot(s.x_m, s.y_m) < 1e-9
    before = odo.state
    odo.update((ModuleState(0.0, 1.0), ModuleState(0.0, 1.0)), 5.0)  # stale gap: not integrated
    assert odo.state.x_m == before.x_m


def test_skid_drops_sideways_and_drives_sides() -> None:
    core = DriverCore(CoreParams(drive_type="skid", geometry=SwerveGeometry(track_m=0.3)))
    _, out = drive(core, 0.0, 3.0, (0.2, 0.3, 0.0), Source.MANUAL)
    assert out.body_cmd[1] == 0.0  # no crab on a skid-steer base
    assert out.steer_target_rad == (0.0, 0.0)
    assert out.wheel_speed_m_s == pytest.approx((0.2, 0.2))
    core = DriverCore(CoreParams(drive_type="skid", geometry=SwerveGeometry(track_m=0.3)))
    _, out = drive(core, 0.0, 3.0, (0.0, 0.0, 1.0), Source.MANUAL)
    # spin in place: left side backwards, right side forwards (module 0 = left at +track/2)
    assert out.wheel_speed_m_s[0] == pytest.approx(-0.15, abs=1e-6)
    assert out.wheel_speed_m_s[1] == pytest.approx(0.15, abs=1e-6)


def test_skid_keeps_limits_and_timeouts() -> None:
    core = DriverCore(CoreParams(drive_type="skid"))
    t, out = drive(core, 0.0, 3.0, (2.0, 0.0, 0.0), Source.MANUAL)
    assert max(abs(s) for s in out.wheel_speed_m_s) <= 0.3 + 1e-9  # manual top speed
    t, out = drive(core, t, 0.4, None)  # teleop stops: 300 ms dead-man
    assert out.wheel_speed_m_s == (0.0, 0.0)
    assert out.timed_out or out.source is Source.NONE


def test_drive_type_validated() -> None:
    with pytest.raises(ValueError):
        CoreParams(drive_type="tank")
