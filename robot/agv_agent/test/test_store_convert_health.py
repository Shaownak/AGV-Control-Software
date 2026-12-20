import math
import time
from pathlib import Path

import pytest
from fleet_api.models import ConfigKind

from agv_agent.config_store import ConfigStore
from agv_agent.convert import localization_score, quaternion_yaw, scan_to_msg, sonar_to_msg
from agv_agent.system_health import SystemMonitor


def test_store_persists_versions_and_active(tmp_path: Path) -> None:
    s = ConfigStore(tmp_path)
    assert s.put(ConfigKind.PARAMS, "base", 3, {"a": 1})[0]
    assert not s.put(ConfigKind.PARAMS, "base", 2, {"a": 0})[0]
    assert s.put(ConfigKind.PARAMS, "base", 2, {"a": 0}, force=True)[0]  # rollback
    assert s.put(ConfigKind.MAP, "hall", 1, {"x": b"\x89PNG"})[0]
    s.set_active(ConfigKind.MAP, "hall")
    again = ConfigStore(tmp_path)
    assert again.get(ConfigKind.PARAMS, "base").version == 2  # type: ignore[union-attr]
    assert again.get(ConfigKind.MAP, "hall").body == {"x": b"\x89PNG"}  # type: ignore[union-attr]
    assert again.active_id(ConfigKind.MAP) == "hall" and again.next_version(ConfigKind.MAP, "hall") == 2
    assert [i.active for i in again.items(ConfigKind.MAP)] == [True]
    assert not s.put(ConfigKind.PARAMS, "../evil", 1, {})[0]
    with pytest.raises(KeyError):
        s.set_active(ConfigKind.MAP, "nope")


def test_store_reports_corrupt_files(tmp_path: Path) -> None:
    (tmp_path / "params").mkdir()
    (tmp_path / "params" / "bad.msgpack").write_bytes(b"\xc1")
    s = ConfigStore(tmp_path)
    assert s.load_errors and s.get(ConfigKind.PARAMS, "bad") is None


def test_scan_downsampling_keeps_nearest_and_rotates() -> None:
    ranges = [5.0] * 720
    ranges[100] = 0.8  # thin obstacle in one beam
    ranges[200] = math.inf
    msg = scan_to_msg(1, 0.0, ranges, -math.pi, 2 * math.pi / 720, 0.2, 12.0, math.pi, (1.0, 2.0, 0.5))
    assert len(msg.ranges_mm) == 360 and msg.angle_increment == pytest.approx(2 * math.pi / 360)
    assert msg.ranges_mm[50] == 800 and msg.ranges_mm[0] == 5000
    assert msg.angle_min == pytest.approx(0.0)  # laser mounted backwards (yaw pi)
    assert msg.pose.x == 1.0
    empty = scan_to_msg(1, 0.0, [math.inf] * 10, 0.0, 0.1, 0.2, 12.0, 0.0, (0, 0, 0))
    assert empty.ranges_mm == [0] * 10


def test_sonar_and_helpers() -> None:
    msg = sonar_to_msg(1, 0.0, [0.5, math.inf, 3.9, 4.5, 0.02, 1.0, 1.0, 1.0], 4.0)
    assert msg.ranges_mm[:5] == [500, 0, 3900, 0, 20]
    assert quaternion_yaw(0, 0, math.sin(0.3), math.cos(0.3)) == pytest.approx(0.6)
    assert localization_score(0.0025, 0.0025, 0.0025) > 0.8
    assert 0.4 < localization_score(0.05, 0.05, 0.03) < 0.5  # agent's initial pose
    assert localization_score(0.25, 0.25, 0.5) < 0.2 and localization_score(math.nan, 0, 0) == 0.0


def test_system_monitor_reads_proc(tmp_path: Path) -> None:
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "stat").write_text("cpu  100 0 100 800 0 0 0 0 0 0\n")
    (proc / "meminfo").write_text("MemTotal: 1000 kB\nMemAvailable: 250 kB\n")
    (proc / "uptime").write_text("123.4 50.0\n")
    temp = tmp_path / "temp"
    temp.write_text("61500\n")
    mon = SystemMonitor(str(tmp_path), str(proc), str(temp))
    first = mon.sample()
    assert first.mem_pct == pytest.approx(75.0) and first.cpu_temp_c == 61.5 and first.uptime_s == 123.4
    (proc / "stat").write_text("cpu  200 0 200 900 0 0 0 0 0 0\n")  # +200 busy, +100 idle
    assert mon.sample().cpu_pct == pytest.approx(200 / 300 * 100)
    missing = SystemMonitor(str(tmp_path), str(tmp_path / "none"), str(tmp_path / "none")).sample()
    assert missing.cpu_temp_c == 0.0 and missing.mem_pct == 0.0


def test_grid_to_mapdoc_flips_rows_and_classifies(tmp_path: Path) -> None:
    from agv_agent.maps import (
        FREE_PX,
        OCCUPIED_PX,
        UNKNOWN_PX,
        grid_to_mapdoc,
        occupancy_to_pixels,
        write_map_server_files,
    )

    # 3 x 2 grid, row 0 = bottom: [free, occupied, unknown] / [50 (unknown), 10 (free), 100 (occupied)]
    data = [0, 100, -1, 50, 10, 100]
    px = occupancy_to_pixels(3, 2, data)
    assert list(px) == [UNKNOWN_PX, FREE_PX, OCCUPIED_PX, FREE_PX, OCCUPIED_PX, UNKNOWN_PX]  # top row first
    doc = grid_to_mapdoc("hall", 2, "Hall", 3, 2, 0.05, -1.0, -2.0, data)
    assert doc.checksum_ok() and doc.origin.x == -1.0 and doc.width == 3
    yaml_path = write_map_server_files(doc, tmp_path / "maps")
    text = yaml_path.read_text()
    assert "image: hall_v2.png" in text and "origin: [-1.0, -2.0, 0.0]" in text
    assert (tmp_path / "maps" / "hall_v2.png").read_bytes() == doc.image_png
    with pytest.raises(ValueError):
        occupancy_to_pixels(2, 2, [0])


def test_nav_supervisor_starts_restarts_and_switches(tmp_path: Path) -> None:
    import sys

    from agv_agent.nav_supervisor import NavLaunch, NavSupervisor, ros2_launch_command

    assert ros2_launch_command(7, NavLaunch("localization", "/m.yaml"))[-1] == "map:=/m.yaml"
    assert "nav2:=false" in ros2_launch_command(7, NavLaunch("slam"), nav2=False)
    assert not any(a.startswith("nav2") for a in ros2_launch_command(7, NavLaunch("slam")))
    with pytest.raises(ValueError):
        NavLaunch("localization")
    marker = tmp_path / "runs.txt"
    # close the file before sleeping: a child stopped mid-sleep must already have written its mark
    script = f"f = open(r'{marker}', 'a'); f.write('x'); f.close(); import time, sys; time.sleep(float(sys.argv[1]))"
    sup = NavSupervisor(lambda nl: [sys.executable, "-c", script, "30" if nl.mode == "slam" else "0"],
                        stop_timeout_s=5.0, restart_delay_s=0.0)
    import time

    sup.start(NavLaunch("slam"))
    assert sup.running
    deadline = time.monotonic() + 10
    while not (marker.exists() and marker.read_text()) and time.monotonic() < deadline:  # child wrote its mark
        time.sleep(0.05)
    sup.start(NavLaunch("odom_only"))  # switch: old child stopped, new one exits at once
    deadline = time.monotonic() + 10
    while sup.running and time.monotonic() < deadline:
        time.sleep(0.05)
    sup.poll(now=0.0)
    sup.poll(now=1.0)  # died -> restarted
    assert sup.restarts == 1
    sup.stop()
    assert not sup.running and marker.read_text().count("x") >= 2


def test_link_monitor_picks_lowest_metric_up_route(tmp_path: Path) -> None:
    from fleet_api.models import LinkType

    from agv_agent.link import LinkMonitor

    sysnet, proc = tmp_path / "sys", tmp_path / "proc"
    for iface, state in (("eth0", "up"), ("wlan0", "up")):
        (sysnet / iface).mkdir(parents=True)
        (sysnet / iface / "operstate").write_text(state + "\n")
    proc.mkdir()
    header = "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"
    routes = ("eth0\t00000000\t0100000A\t0003\t0\t0\t100\t00000000\t0\t0\t0\n"
              "wlan0\t00000000\t0101000A\t0003\t0\t0\t600\t00000000\t0\t0\t0\n"
              "eth0\t0000000A\t00000000\t0001\t0\t0\t100\t00FFFFFF\t0\t0\t0\n")
    (proc / "route").write_text(header + routes)
    (proc / "wireless").write_text("Inter-| sta-|   Quality        |   Discarded packets\n face | tus | link level noise |\n"
                                   " wlan0: 0000   54.  -63.  -256        0      0      0      0      0        0\n")
    mon = LinkMonitor(["eth0"], ["wlan0"], str(sysnet), str(proc))
    st = mon.sample()
    assert st.info.type is LinkType.WIRED and st.wired_up and st.wifi_up  # wired preferred (metric 100)
    (sysnet / "eth0" / "operstate").write_text("down\n")  # cable unplugged -> Wi-Fi route carries traffic
    st = mon.sample()
    assert st.info.type is LinkType.WIFI and st.info.rssi_dbm == -63.0 and not st.wired_up
    (sysnet / "wlan0" / "operstate").write_text("down\n")
    assert mon.sample().info.type is LinkType.UNKNOWN


def test_live_map_message_matches_the_saved_map_and_is_fast_for_a_large_hall() -> None:
    from array import array

    from agv_agent.maps import FREE_PX, OCCUPIED_PX, UNKNOWN_PX, grid_to_live_map, occupancy_to_pixels

    msg = grid_to_live_map(1, 5.0, 3, 2, 0.05, -1.0, -2.0, array("b", [0, 100, -1, 50, 10, 100]))
    assert (msg.agv_id, msg.stamp, msg.width, msg.height, msg.origin.x, msg.origin.y) == (1, 5.0, 3, 2, -1.0, -2.0)
    assert msg.image_png.startswith(b"\x89PNG")
    # every occupancy value, thresholds included (25 and 65 are still unknown)
    px = occupancy_to_pixels(102, 1, array("b", range(-1, 101)))
    assert px == bytes([UNKNOWN_PX] + [FREE_PX] * 25 + [UNKNOWN_PX] * 41 + [OCCUPIED_PX] * 35)
    t = time.perf_counter()
    grid_to_live_map(1, 5.0, 2000, 2000, 0.05, 0.0, 0.0, array("b", bytes(4_000_000)))
    assert time.perf_counter() - t < 1.0  # 100 m x 100 m; the per-cell loop took several seconds
