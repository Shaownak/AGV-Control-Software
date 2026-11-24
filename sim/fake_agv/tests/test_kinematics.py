import math

import pytest

from fake_agv.kinematics import integrate_pose, limit_accel, module_ik, swerve_ik


def test_straight() -> None:
    left, right = swerve_ik(0.4, 0.0, 0.0, 0.4)
    assert left.angle_rad == pytest.approx(0.0) and left.speed_m_s == pytest.approx(0.4)
    assert right.angle_rad == pytest.approx(0.0) and right.speed_m_s == pytest.approx(0.4)


def test_crab_left() -> None:
    left, right = swerve_ik(0.0, 0.3, 0.0, 0.4)
    for m in (left, right):
        assert abs(m.angle_rad) == pytest.approx(math.pi / 2)
        assert abs(m.speed_m_s) == pytest.approx(0.3)


def test_spin_in_place() -> None:
    left, right = swerve_ik(0.0, 0.0, 1.0, 0.4)
    # modules at +-0.2 m on y: wheel velocity is along -x (left) / +x (right)
    assert left.angle_rad == pytest.approx(0.0) and left.speed_m_s == pytest.approx(-0.2)
    assert right.angle_rad == pytest.approx(0.0) and right.speed_m_s == pytest.approx(0.2)


def test_wheel_flip_instead_of_turning_past_90() -> None:
    m = module_ik(-0.3, 0.0, 0.0, 0.0, 0.2)
    assert m.angle_rad == pytest.approx(0.0)
    assert m.speed_m_s == pytest.approx(-0.3)
    m = module_ik(-0.3, -0.1, 0.0, 0.0, 0.2)
    assert -math.pi / 2 < m.angle_rad <= math.pi / 2


def test_zero() -> None:
    m = module_ik(0.0, 0.0, 0.0, 0.0, 0.2)
    assert m.angle_rad == 0.0 and m.speed_m_s == 0.0


def test_limit_accel() -> None:
    v = (0.0, 0.0, 0.0)
    for _ in range(10):
        v = limit_accel(v, (0.5, 0.0, 0.0), 0.44, 2.0, 0.1)
    assert v[0] == pytest.approx(0.44)
    v = limit_accel(v, (0.5, 0.0, 0.0), 0.44, 2.0, 1.0)
    assert v[0] == pytest.approx(0.5)


def test_integrate_pose_body_frame() -> None:
    x, y, th = integrate_pose(0.0, 0.0, math.pi / 2, 1.0, 0.0, 0.0, 1.0)
    assert x == pytest.approx(0.0, abs=1e-9) and y == pytest.approx(1.0) and th == pytest.approx(math.pi / 2)
    x, y, _th = integrate_pose(0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 1.0)  # crab left
    assert x == pytest.approx(0.0, abs=1e-9) and y == pytest.approx(1.0)
