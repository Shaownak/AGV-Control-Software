"""Headless navigation check against `agv.launch.py sim:=true nav_mode:=slam`.

Enables motion (`motion_enable`), sends NavigateToPose goals in the map frame and compares the true position
(the mock base's exact odometry; map == odom at the start of SLAM) with each goal.

  ros2 run agv_bringup sim_nav_check --ros-args -r __ns:=/agv_01 -p goals:="[5.0, 1.0, 0.0, 5.5, 9.0, 1.57]"
Exit code 0 = every goal reached within `tolerance_m`.
"""

from __future__ import annotations

import math
import sys
import time

import rclpy
from action_msgs.msg import GoalStatus
from geometry_msgs.msg import PoseStamped
from nav2_msgs.action import NavigateToPose
from nav_msgs.msg import Odometry
from rclpy.action import ActionClient
from rclpy.node import Node
from std_srvs.srv import SetBool


class SimNavCheck(Node):
    def __init__(self) -> None:
        super().__init__("sim_nav_check")
        flat = list(self.declare_parameter("goals", [5.0, 1.0, 0.0, 5.5, 9.0, 1.57, 0.0, 0.0, 0.0]).value)
        self.tolerance = float(self.declare_parameter("tolerance_m", 0.3).value)
        self.goal_timeout = float(self.declare_parameter("goal_timeout_s", 120.0).value)
        self.startup_timeout = float(self.declare_parameter("startup_timeout_s", 90.0).value)
        if len(flat) % 3:
            raise ValueError("goals must be a flat list of x, y, yaw triples")
        self.goals = [tuple(flat[i:i + 3]) for i in range(0, len(flat), 3)]
        self.pose: tuple[float, float] | None = None
        self.max_speed = 0.0
        self.create_subscription(Odometry, "odom", self._on_odom, 10)
        self.enable = self.create_client(SetBool, "motion_enable")
        self.nav = ActionClient(self, NavigateToPose, "navigate_to_pose")

    def _on_odom(self, msg: Odometry) -> None:
        self.pose = (msg.pose.pose.position.x, msg.pose.pose.position.y)
        self.max_speed = max(self.max_speed, math.hypot(msg.twist.twist.linear.x, msg.twist.twist.linear.y))

    def _spin_until(self, done: object, timeout_s: float) -> bool:
        end = time.monotonic() + timeout_s
        while time.monotonic() < end:
            rclpy.spin_once(self, timeout_sec=0.1)
            if done():  # type: ignore[operator]
                return True
        return False

    def run(self) -> bool:
        log = self.get_logger()
        if not self.enable.wait_for_service(timeout_sec=self.startup_timeout):
            log.error("motion_enable service not available")
            return False
        # Homing takes ~1 s in mock mode; the Mega ignores an enable before that, so retry until moving is allowed.
        if not self.nav.wait_for_server(timeout_sec=self.startup_timeout):
            log.error("navigate_to_pose action server not available")
            return False
        for _ in range(10):
            fut = self.enable.call_async(SetBool.Request(data=True))
            self._spin_until(fut.done, 5.0)
            self._spin_until(lambda: False, 1.0)
        ok = True
        for x, y, yaw in self.goals:
            ok = self._go(x, y, yaw) and ok
        log.info(f"max measured speed {self.max_speed:.3f} m/s")
        if self.max_speed > 0.5 + 0.02:
            log.error("speed limit exceeded")
            ok = False
        return ok

    def _go(self, x: float, y: float, yaw: float) -> bool:
        log = self.get_logger()
        goal = NavigateToPose.Goal()
        goal.pose = PoseStamped()
        goal.pose.header.frame_id = "map"
        goal.pose.header.stamp = self.get_clock().now().to_msg()
        goal.pose.pose.position.x, goal.pose.pose.position.y = x, y
        goal.pose.pose.orientation.z, goal.pose.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
        t0 = time.monotonic()
        send = self.nav.send_goal_async(goal)
        if not self._spin_until(send.done, 10.0) or not send.result().accepted:
            log.error(f"goal ({x}, {y}) rejected")
            return False
        result = send.result().get_result_async()
        if not self._spin_until(result.done, self.goal_timeout):
            log.error(f"goal ({x}, {y}) timed out")
            send.result().cancel_goal_async()
            return False
        status = result.result().status
        err = math.hypot(self.pose[0] - x, self.pose[1] - y) if self.pose else math.inf
        passed = status == GoalStatus.STATUS_SUCCEEDED and err <= self.tolerance
        (log.info if passed else log.error)(
            f"goal ({x:.2f}, {y:.2f}): status {status}, position error {err:.3f} m, {time.monotonic() - t0:.1f} s")
        return passed


def main(args: list[str] | None = None) -> None:
    rclpy.init(args=args)
    node = SimNavCheck()
    try:
        ok = node.run()
    finally:
        node.destroy_node()
        rclpy.shutdown()
    sys.exit(0 if ok else 1)
