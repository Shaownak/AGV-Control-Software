"""ROS 2 node `scan_odometry`: movement from the LiDAR for robots without wheel encoders (see scan_odometry.py).

Subscribes `scan` and `odom` (commanded movement = first guess), uses TF base_link <- scan frame. Publishes `odom_scan`
(nav_msgs/Odometry) and `odom_scan_ok` (std_msgs/Bool) for every scan. The agent stops autonomous driving while the
scans do not match. Parameters: base_frame, odom_frame, and the fields of ScanOdomParams.
"""

from __future__ import annotations

import math
from dataclasses import asdict
from typing import Any

import numpy as np
import rclpy
from nav_msgs.msg import Odometry
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import LaserScan
from std_msgs.msg import Bool
from tf2_ros import Buffer, TransformException, TransformListener

from .scan_odometry import Pose, ScanOdometry, ScanOdomParams, between, transform

MATCHED_VAR = (1e-4, 1e-4)  # position m^2, heading rad^2
LOST_VAR = (0.05, 0.1)  # commanded movement only


def _yaw(q: Any) -> float:
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


class ScanOdometryNode(Node):
    def __init__(self) -> None:
        super().__init__("scan_odometry")
        defaults = asdict(ScanOdomParams())
        self.odo = ScanOdometry(ScanOdomParams(
            **{k: type(v)(self.declare_parameter(k, v).value) for k, v in defaults.items()}))
        self.base_frame = str(self.declare_parameter("base_frame", "base_link").value)
        self.odom_frame = str(self.declare_parameter("odom_frame", "odom").value)
        self.tf_buffer = Buffer()
        self.tf_listener = TransformListener(self.tf_buffer, self)
        self._mount: Pose | None = None
        self._wheel: Pose | None = None
        self._wheel_at_scan: Pose | None = None
        self.pub = self.create_publisher(Odometry, "odom_scan", 10)
        self.pub_ok = self.create_publisher(Bool, "odom_scan_ok", 10)
        self.create_subscription(Odometry, "odom", self._on_odom, 10)
        self.create_subscription(LaserScan, "scan", self._on_scan, qos_profile_sensor_data)

    def _on_odom(self, msg: Any) -> None:
        p = msg.pose.pose
        self._wheel = (p.position.x, p.position.y, _yaw(p.orientation))

    def _on_scan(self, msg: Any) -> None:
        if self._mount is None:
            try:
                tf = self.tf_buffer.lookup_transform(self.base_frame, msg.header.frame_id, Time()).transform
            except TransformException:
                return  # mounting unknown yet
            self._mount = (tf.translation.x, tf.translation.y, _yaw(tf.rotation))
        r = np.asarray(msg.ranges, dtype=np.float64)
        a = msg.angle_min + msg.angle_increment * np.arange(len(r))
        ok = np.isfinite(r) & (r >= msg.range_min) & (r <= msg.range_max)
        pts = transform(self._mount, np.column_stack([r[ok] * np.cos(a[ok]), r[ok] * np.sin(a[ok])]))
        moved = between(self._wheel_at_scan, self._wheel) if self._wheel and self._wheel_at_scan else None
        self._wheel_at_scan = self._wheel
        was_ok = self.odo.ok
        matched = self.odo.update(msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9, pts, moved)
        if was_ok and not matched:
            self.get_logger().warning("scans do not match: using the commanded movement", throttle_duration_sec=5.0)
        self.pub_ok.publish(Bool(data=matched))
        out = Odometry()
        out.header.stamp, out.header.frame_id, out.child_frame_id = msg.header.stamp, self.odom_frame, self.base_frame
        x, y, yaw = self.odo.pose
        out.pose.pose.position.x, out.pose.pose.position.y = x, y
        out.pose.pose.orientation.z, out.pose.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
        t = out.twist.twist
        t.linear.x, t.linear.y, t.angular.z = self.odo.twist
        var_xy, var_yaw = MATCHED_VAR if matched else LOST_VAR
        for i, v in ((0, var_xy), (7, var_xy), (14, 1e6), (21, 1e6), (28, 1e6), (35, var_yaw)):
            out.pose.covariance[i] = v
            out.twist.covariance[i] = v * 10 if v < 1 else v  # speed = difference of two positions 0.1 s apart
        self.pub.publish(out)


def main() -> None:
    rclpy.init()
    node = ScanOdometryNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()  # the signal handler may have shut the context down already
