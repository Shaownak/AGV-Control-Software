import math

import pytest

from agv_base_driver.swerve import (
    ModuleState,
    SwerveGeometry,
    alignment_scale,
    forward,
    inverse,
    rate_limit,
    wrap,
)

G = SwerveGeometry(track_m=0.40)
ZERO = (0.0, 0.0)


def approx_state(s: ModuleState, angle: float, speed: float) -> None:
    assert s.angle_rad == pytest.approx(angle, abs=1e-9)
    assert s.speed_m_s == pytest.approx(speed, abs=1e-9)


def test_straight_ahead() -> None:
    r = inverse(0.4, 0.0, 0.0, ZERO, G)
    for m in r.modules:
        approx_state(m, 0.0, 0.4)
    assert r.reachable


def test_reverse_uses_flip_not_180_deg_turn() -> None:
    r = inverse(-0.3, 0.0, 0.0, ZERO, G)
    for m in r.modules:
        approx_state(m, 0.0, -0.3)


def test_crab_left_and_right() -> None:
    left = inverse(0.0, 0.3, 0.0, ZERO, G)
    for m in left.modules:
        approx_state(m, math.pi / 2, 0.3)
    right = inverse(0.0, -0.3, 0.0, ZERO, G)
    for m in right.modules:
        approx_state(m, -math.pi / 2, 0.3)


def test_spin_in_place() -> None:
    r = inverse(0.0, 0.0, 1.0, ZERO, G)
    approx_state(r.modules[0], 0.0, -0.2)  # left module rolls backward
    approx_state(r.modules[1], 0.0, 0.2)


def test_prefers_least_steering_motion() -> None:
    # crab right while the wheels already point +90: -90 direct vs +90 flipped -> keep +90 and reverse
    r = inverse(0.0, -0.3, 0.0, (math.pi / 2, math.pi / 2), G)
    for m in r.modules:
        approx_state(m, math.pi / 2, -0.3)


def test_holds_angle_when_stopped() -> None:
    r = inverse(0.0, 0.0, 0.0, (0.7, -0.4), G)
    approx_state(r.modules[0], 0.7, 0.0)
    approx_state(r.modules[1], -0.4, 0.0)


def test_narrow_steering_range_flags_unreachable() -> None:
    g = SwerveGeometry(track_m=0.4, steer_min_rad=-math.radians(30), steer_max_rad=math.radians(30))
    r = inverse(0.0, 0.3, 0.0, ZERO, g)  # needs 90 deg
    assert not r.reachable
    assert all(m.speed_m_s == 0.0 for m in r.modules)
    assert all(abs(m.angle_rad) <= math.radians(30) + 1e-9 for m in r.modules)


@pytest.mark.parametrize(
    "cmd",
    [(0.4, 0.0, 0.0), (0.0, 0.3, 0.0), (0.2, 0.2, 0.0), (0.3, 0.1, 0.5), (-0.2, 0.1, -0.8), (0.0, 0.0, 1.2)],
)
def test_forward_inverts_inverse(cmd: tuple[float, float, float]) -> None:
    r = inverse(*cmd, ZERO, G)
    assert forward(r.modules, G) == pytest.approx(cmd, abs=1e-9)


def test_wheel_speed_conversions() -> None:
    rpm = G.speed_to_rpm(0.5)
    assert rpm == pytest.approx(93.62, abs=0.01)  # 0.5 m/s on a 102 mm wheel
    assert G.rpm_to_speed(rpm) == pytest.approx(0.5)


def test_rate_limit_and_alignment() -> None:
    assert rate_limit(0.0, 1.0, math.pi, 0.1) == pytest.approx(math.pi * 0.1)
    assert rate_limit(0.0, 0.01, math.pi, 0.1) == pytest.approx(0.01)
    targets = (ModuleState(0.0, 0.3), ModuleState(0.0, 0.3))
    assert alignment_scale((0.0, 0.0), targets) == pytest.approx(1.0)
    assert alignment_scale((math.pi / 3, 0.0), targets) == pytest.approx(0.5)
    assert alignment_scale((math.pi / 2, 0.0), targets) == pytest.approx(0.0, abs=1e-12)


def test_wrap_and_validation() -> None:
    assert wrap(3 * math.pi) == pytest.approx(math.pi)
    assert wrap(-math.pi) == pytest.approx(math.pi)
    with pytest.raises(ValueError):
        SwerveGeometry(track_m=0)
    with pytest.raises(ValueError):
        SwerveGeometry(steer_min_rad=0.1, steer_max_rad=1.0)


def test_odometry_scales_apply_to_distance_and_rotation() -> None:
    from agv_base_driver.odometry import Odometry

    g = SwerveGeometry(track_m=0.4, wheel_diameter_m=0.1, steer_min_rad=-math.pi / 2, steer_max_rad=math.pi / 2)
    odo = Odometry(g, linear_scale=1.1, angular_scale=0.9)
    straight = (ModuleState(0.0, 0.5), ModuleState(0.0, 0.5))
    for _ in range(10):
        odo.update(straight, 0.1)
    assert odo.state.x_m == pytest.approx(0.55)
    odo.reset()
    spin = (ModuleState(0.0, -0.2), ModuleState(0.0, 0.2))  # wz = 0.4 / 0.4 = 1 rad/s unscaled
    odo.update(spin, 0.1)
    assert odo.state.wz_rad_s == pytest.approx(0.9)
