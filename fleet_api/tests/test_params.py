import math

import pytest
from pydantic import ValidationError

from fleet_api.params import (
    PARAM_SPECS,
    ParamSet,
    ParamTarget,
    camera_intrinsics,
    changed,
    check_values,
    defaults,
    hfov_rad,
    ros_overrides,
)


def test_catalog_is_complete_and_consistent() -> None:
    names = [s.name for s in PARAM_SPECS]
    assert len(names) == len(set(names))
    for s in PARAM_SPECS:
        assert s.min <= s.default <= s.max, s.name
        assert s.description and s.group
    # Safety limits are never tunable from here (rule 6).
    assert not any("speed_m_s" in n or "accel" in n for n in names)
    assert math.isclose(hfov_rad(defaults()["camera.front.fx"]), math.radians(60.0), abs_tol=1e-3)


def test_values_are_validated() -> None:
    assert check_values({"odometry.linear_scale": 1.05}) == []
    assert "unknown" in check_values({"nope": 1.0})[0]
    assert "outside" in check_values({"odometry.linear_scale": 1.5})[0]
    assert "finite" in check_values({"imu.gyro_bias_z_rad_s": math.nan})[0]
    assert "below" in check_values({"steering.min_deg": 0.0, "steering.max_deg": 0.0})[0]
    with pytest.raises(ValidationError):
        ParamSet(params_version=1, values={"drive.track_m": 5.0})
    with pytest.raises(ValidationError):
        ParamSet(params_version=2, based_on=2)


def test_ros_overrides_and_helpers() -> None:
    values = {"steering.home_offset_left_deg": 1.234, "odometry.angular_scale": 0.98, "lidar.yaw_rad": 3.1}
    mega = ros_overrides(values, ParamTarget.MEGA)
    assert mega["home_offset_cdeg_0"] == 123 and mega["steer_min_cdeg"] == -9000
    assert isinstance(mega["home_offset_cdeg_0"], int)
    assert ros_overrides(values, ParamTarget.BASE)["odom_angular_scale"] == pytest.approx(0.98)
    assert ros_overrides(values, ParamTarget.URDF)["lidar_yaw_rad"] == pytest.approx(3.1)
    assert camera_intrinsics({"camera.rear.fx": 900.0}, "rear")["fx"] == 900.0
    assert changed({}, values) == sorted(values, key=[s.name for s in PARAM_SPECS].index)
    ps = ParamSet(params_version=3, values=values, based_on=1)
    assert ps.resolved()["drive.track_m"] == pytest.approx(0.40)
    assert ParamSet.model_validate(ps.to_doc()) == ps
