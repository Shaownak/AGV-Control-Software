import math

import pytest

from fleet_api import tsgen
from fleet_api.limits import SafetyLimits, clamp_velocity


def test_default_limits_match_safety_rules() -> None:
    lim = SafetyLimits()
    assert lim.max_speed_m_s == 0.5
    assert lim.max_accel_m_s2 == 0.44
    assert lim.manual_max_speed_m_s == 0.3
    assert lim.deadman_timeout_s == 0.3
    assert lim.cmd_timeout_manual_s == 0.3
    assert lim.cmd_timeout_auto_s == 0.5


def test_limits_validation() -> None:
    with pytest.raises(ValueError):
        SafetyLimits(max_speed_m_s=0.2, manual_max_speed_m_s=0.3)
    with pytest.raises(ValueError):
        SafetyLimits(max_accel_m_s2=-1)


def test_clamp_velocity() -> None:
    vx, vy, wz = clamp_velocity(3.0, 4.0, 5.0, 0.5, 1.0)
    assert math.isclose(math.hypot(vx, vy), 0.5)
    assert math.isclose(vx / vy, 0.75)
    assert wz == 1.0
    assert clamp_velocity(math.nan, 0.0, 0.0, 0.5, 1.0) == (0.0, 0.0, 0.0)
    assert clamp_velocity(0.1, 0.0, -0.2, 0.5, 1.0) == (0.1, 0.0, -0.2)


def test_tsgen_output() -> None:
    text = tsgen.generate()
    assert "export interface AgvStatus {" in text
    assert 'export type AgvState = "BOOTING"' in text
    assert "export interface RouteLane {" in text
    assert "  from: string;" in text  # alias, not the Python field name


def test_generated_file_up_to_date() -> None:
    assert tsgen.main(["--check"]) == 0, "run: python -m fleet_api.tsgen"
