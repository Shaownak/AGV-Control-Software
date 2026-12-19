"""LiDAR driver watchdog: when it restarts the driver, and how it finds the process (no ROS)."""

from __future__ import annotations

import signal
from pathlib import Path

import pytest

from agv_bringup.lidar_guard import KILL, GuardLogic, find_driver


def guard() -> GuardLogic:
    return GuardLogic(timeout_s=3.0, start_grace_s=15.0, kill_after_s=5.0)


def test_scans_keep_the_driver_running() -> None:
    g = guard()
    for i in range(100):
        g.on_scan(i * 0.5)
        assert g.tick(i * 0.5, 10) is None


def test_usb_drop_restarts_once_then_forces() -> None:
    g = guard()
    g.tick(0.0, 10)
    g.on_scan(1.0)
    assert g.tick(3.9, 10) is None
    assert g.tick(4.0, 10) is signal.SIGTERM
    assert g.tick(4.5, 10) is None  # asked once, waits
    assert g.tick(9.0, 10) is KILL


def test_new_driver_gets_time_to_start_and_is_not_judged_by_old_scans() -> None:
    g = guard()
    g.tick(0.0, 10)
    g.on_scan(1.0)
    assert g.tick(5.0, 10) is signal.SIGTERM
    assert g.tick(7.0, None) is None
    assert g.tick(9.0, 11) is None
    assert g.tick(23.5, 11) is None
    assert g.tick(24.0, 11) is signal.SIGTERM  # no scan within start_grace_s


def test_bad_parameters_are_refused() -> None:
    with pytest.raises(ValueError):
        GuardLogic(0.0, 15.0, 5.0)


def test_find_driver_matches_program_and_namespace(tmp_path: Path) -> None:
    def proc(pid: str, *argv: str) -> None:
        (tmp_path / pid).mkdir()
        (tmp_path / pid / "cmdline").write_bytes("\0".join((*argv, "")).encode())

    proc("7", "/bin/bash", "-c", "rplidar_composition __ns:=/agv_01")
    proc("8", "/opt/x/rplidar_composition", "--ros-args", "-r", "__ns:=/agv_02")
    proc("9", "/opt/x/rplidar_composition", "--ros-args", "-r", "__ns:=/agv_01")
    (tmp_path / "self").mkdir()
    assert find_driver("/agv_01", tmp_path) == 9
    assert find_driver("/agv_03", tmp_path) is None
