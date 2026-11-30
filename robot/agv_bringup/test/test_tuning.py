from pathlib import Path

import msgpack
import pytest
from fleet_api.params import ParamSet

from agv_bringup.tuning import launch_overrides, stored_values


def store(tmp: Path, body: object) -> None:
    folder = tmp / "config" / "params"
    folder.mkdir(parents=True)
    (folder / "tuning.msgpack").write_bytes(msgpack.packb({"version": 2, "checksum": "", "body": body}))


def test_stored_values_round_trip_and_bad_files(tmp_path: Path) -> None:
    assert stored_values(tmp_path) == {}
    ps = ParamSet(params_version=2, values={"lidar.yaw_rad": 3.10, "odometry.linear_scale": 0.97})
    store(tmp_path, ps.to_doc())
    assert stored_values(tmp_path) == {"lidar.yaw_rad": 3.10, "odometry.linear_scale": 0.97}
    (tmp_path / "config" / "params" / "tuning.msgpack").write_bytes(b"\x00garbage")
    assert stored_values(tmp_path) == {}


def test_only_set_values_override_launch_defaults() -> None:
    urdf, base = launch_overrides({
        "lidar.yaw_rad": 3.10, "drive.track_m": 0.42, "steering.home_offset_left_deg": -1.5,
        "imu.gyro_bias_z_rad_s": 0.004,
    })
    assert urdf == {"lidar_yaw_rad": "3.1", "track_m": "0.42"}  # lidar_x_m etc. keep their launch arguments
    assert base["mega.home_offset_cdeg_0"] == -150 and "mega.home_offset_cdeg_1" not in base
    assert base["gyro_bias_z_rad_s"] == pytest.approx(0.004) and base["track_m"] == pytest.approx(0.42)
    assert launch_overrides({}) == ({}, {})
