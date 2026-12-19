"""lidar_guard node: ends the LiDAR driver when `scan` stops, so that the launch file's respawn reconnects it after a
USB drop (logic and reasons: lidar_guard.py). Started by agv.launch.py next to the real driver."""

from __future__ import annotations

import contextlib
import os
import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan

from .lidar_guard import GuardLogic, find_driver


class LidarGuard(Node):
    def __init__(self) -> None:
        super().__init__("lidar_guard")
        self.logic = GuardLogic(float(self.declare_parameter("timeout_s", 3.0).value),
                                float(self.declare_parameter("start_grace_s", 15.0).value),
                                float(self.declare_parameter("kill_after_s", 5.0).value))
        check_s = float(self.declare_parameter("check_period_s", 0.5).value)
        if not 0.1 <= check_s <= 5.0:
            raise ValueError("lidar_guard: check_period_s 0.1-5")
        self.create_subscription(LaserScan, "scan", self._on_scan, qos_profile_sensor_data)
        self.create_timer(check_s, self._tick)

    def _on_scan(self, _msg: LaserScan) -> None:
        self.logic.on_scan(time.monotonic())

    def _tick(self) -> None:
        pid = find_driver(self.get_namespace())
        sig = self.logic.tick(time.monotonic(), pid)
        if sig is None or pid is None:
            return
        self.get_logger().warning(f"no LiDAR scans: restarting the driver ({sig.name} to pid {pid})")
        with contextlib.suppress(ProcessLookupError):  # ended by itself
            os.kill(pid, sig)


def main() -> None:
    rclpy.init()
    node = LidarGuard()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
