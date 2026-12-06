"""ROS 2 node `base_driver`: wraps BaseDriver (docs/ros_interfaces.md section 4, topics relative to /agv_<id>/).

Subscribes: cmd_vel (autonomous, 500 ms timeout), cmd_vel_teleop (manual, 300 ms timeout), status (AGV state for
the Mega heartbeat). Publishes: odom, imu, steering_state, battery, sonar, sonar/range_<n>, /diagnostics.
Services: home_steering, motion_enable (std_srvs/SetBool), clear_faults (std_srvs/Trigger).
Command timing uses the monotonic clock, not ROS time, so sim time can never stretch a safety timeout.
"""

from __future__ import annotations

import math
import time
from typing import Any, ClassVar

import rclpy
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from fleet_api.limits import SafetyLimits
from fleet_api.params import SPECS, ParamTarget
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from rcl_interfaces.msg import SetParametersResult
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import BatteryState, Imu, JointState, Range
from std_msgs.msg import Bool, Float64
from std_srvs.srv import SetBool, Trigger

from agv_interfaces.msg import AgvStatus, BaseStatus, SonarArray, SteeringState
from agv_interfaces.srv import HomeSteering

from . import mega_config
from .arduino_link import ArduinoLink, LinkState, SerialTransport, Transport
from .core import CoreParams, DriverCore, modules_from
from .driver import BaseDriver, BaseSnapshot
from .gazebo_hw import GazeboHubMotorBus, GazeboMega
from .hub_motor_bus import BusParams, HubMotorBus, M0601Bus, MockHubMotorBus
from .mega_pwm_bus import MegaPwmBus, PwmParams
from .mock_arduino import MockArduino
from .odometry import Odometry as WheelOdometry
from .protocol import SONAR_NO_ECHO
from .sim_battery import SimBattery
from .swerve import SwerveGeometry

G_M_S2 = 9.80665
CDEG_TO_RAD = math.pi / 18000.0
SONAR_COUNT = 8
DIAG_PERIOD_S = 1.0
BASE_STATUS_PERIOD_S = 0.1
# Fixed covariances until calibrated (TODO(hardware): measure on the AGV).
ODOM_POSE_VAR = 0.01
ODOM_TWIST_VAR = 0.005
IMU_GYRO_VAR = 1e-4
IMU_ACCEL_VAR = 1e-2
# Tunable parameters set on the running node (fleet_api.params, target base, live): ROS name -> (min, max).
LIVE_PARAMS: dict[str, tuple[float, float]] = {
    s.ros_name: (s.min, s.max) for s in SPECS.values() if s.target is ParamTarget.BASE and s.live}


def _yaw_to_quat(yaw: float) -> tuple[float, float, float, float]:
    return 0.0, 0.0, math.sin(yaw / 2.0), math.cos(yaw / 2.0)


class GazeboIO:
    """Moves numbers between the Gazebo bridge topics and GazeboMega / GazeboHubMotorBus."""

    def __init__(self, node: Node, mega: GazeboMega, bus: GazeboHubMotorBus, p: dict[str, Any]) -> None:
        self.mega, self.bus = mega, bus
        self.steer_joints, self.wheel_joints = list(p["gz_steer_joints"]), list(p["gz_wheel_joints"])
        self.pub_steer = [node.create_publisher(Float64, t, 10) for t in p["gz_steer_cmd_topics"]]
        self.pub_wheel = [node.create_publisher(Float64, t, 10) for t in p["gz_wheel_cmd_topics"]]
        self._joints: dict[str, tuple[float, float]] = {}
        node.create_subscription(JointState, p["gz_joint_states_topic"], self._on_joints, qos_profile_sensor_data)

    def _on_joints(self, msg: JointState) -> None:
        for i, name in enumerate(msg.name):
            pos = msg.position[i] if i < len(msg.position) else 0.0
            vel = msg.velocity[i] if i < len(msg.velocity) else 0.0
            self._joints[name] = (pos, vel)

    def before_step(self) -> None:
        sl, sr = (self._joints.get(j, (0.0, 0.0))[0] for j in self.steer_joints)
        wl, wr = (self._joints.get(j, (0.0, 0.0))[1] for j in self.wheel_joints)
        self.mega.set_measured(sl, sr)
        self.bus.set_measured(wl, wr)

    def after_step(self) -> None:
        for pub, value in zip(self.pub_steer, self.mega.steering_command_rad(), strict=True):
            pub.publish(Float64(data=float(value)))
        for pub, value in zip(self.pub_wheel, self.bus.wheel_commands(), strict=True):
            pub.publish(Float64(data=float(value)))


class BaseDriverNode(Node):
    def __init__(self) -> None:
        super().__init__("base_driver")
        p = self._declare_params()
        mega_values = mega_config.resolve(p["mega"])
        geometry = SwerveGeometry(
            track_m=p["track_m"],
            wheel_diameter_m=p["wheel_diameter_m"],
            steer_min_rad=mega_values[mega_config.BY_NAME["steer_min_cdeg"].key] * CDEG_TO_RAD,
            steer_max_rad=mega_values[mega_config.BY_NAME["steer_max_cdeg"].key] * CDEG_TO_RAD,
        )
        limits = SafetyLimits(
            max_speed_m_s=p["max_speed_m_s"],
            max_accel_m_s2=p["max_accel_m_s2"],
            max_yaw_rate_rad_s=p["max_yaw_rate_rad_s"],
            manual_max_speed_m_s=p["manual_max_speed_m_s"],
            cmd_timeout_manual_s=p["cmd_timeout_manual_s"],
            cmd_timeout_auto_s=p["cmd_timeout_auto_s"],
        )
        bus_params = BusParams(max_rpm=p["motor_max_rpm"], invert=tuple(p["motor_invert"]))  # type: ignore[arg-type]
        transport: Transport
        self._mock_mega: MockArduino | None = None
        self._gz: GazeboIO | None = None
        self._mock_bus: MockHubMotorBus | None = None
        bus: HubMotorBus
        clock = self._now
        if p["hardware"] == "mock":
            self.get_logger().warn("hardware=mock: simulated Mega and hub motors, nothing moves")
            self._mock_mega = MockArduino(clock=clock)
            self._mock_mega.battery = SimBattery(
                soc_pct=p["sim_battery_start_pct"], empty_mv=round(p["battery_empty_v"] * 1000),
                full_mv=round(p["battery_full_v"] * 1000), charge_pct_min=p["sim_battery_charge_pct_min"],
                drive_drain_pct_min=p["sim_battery_drive_drain_pct_min"])
            # Dock contacts of the simulated world (sim_scan): closed contacts charge the simulated battery.
            self.create_subscription(Bool, "sim/dock_contact", self._on_dock_contact, 10)
            mock_bus = MockHubMotorBus(bus_params, clock=clock)
            mock_bus.encoder_scale = float(p["sim_encoder_scale"])
            self._mock_bus = mock_bus
            transport, bus = self._mock_mega, mock_bus
        elif p["hardware"] == "gazebo":
            self.get_logger().info("hardware=gazebo: simulated Mega safety chain, steering and wheels in Gazebo")
            mega = GazeboMega(clock=clock)
            gz_bus = GazeboHubMotorBus(mega, bus_params, clock=clock)
            self._mock_mega, transport, bus = mega, mega, gz_bus
            self._gz = GazeboIO(self, mega, gz_bus, p)
        elif p["hardware"] == "testbot":
            self.get_logger().info("hardware=testbot: skid-steer test bot, Mega drives two IBT-2 (open loop)")
            transport = SerialTransport(p["serial_port"], p["serial_baud"])
        else:
            transport = SerialTransport(p["serial_port"], p["serial_baud"])
            bus = M0601Bus(p["rs485_port"], params=bus_params)  # TODO(hardware): raises until implemented
        serial_hw = p["hardware"] in ("real", "testbot")
        link = ArduinoLink(transport, mega_values, clock=clock, auto_home=p["hardware"] != "testbot",
                           boot_delay_s=p["mega_boot_delay_s"] if serial_hw else 0.0)
        if p["hardware"] == "testbot":
            bus = MegaPwmBus(link, PwmParams(full_duty_rpm=p["pwm_full_duty_rpm"], max_duty=p["pwm_max_duty"],
                                             min_duty=p["pwm_min_duty"]), clock=clock)
        core = DriverCore(CoreParams(limits, geometry, p["max_yaw_accel_rad_s2"], drive_type=p["drive_type"]))
        self.driver = BaseDriver(core, link, bus, bus_params)
        self.p = p
        self._apply_live(p)
        # Simulation ground truth (true wheel speeds): the simulated LiDAR and gyro follow it, so a simulated
        # encoder error shows up in odometry exactly like a wrong wheel diameter would on the real AGV.
        self._truth = WheelOdometry(geometry) if self._mock_bus is not None else None
        self._truth_last: float | None = None
        self.pub_truth = self.create_publisher(Odometry, "sim/truth_odom", 10) if self._truth else None
        self.add_on_set_parameters_callback(self._on_set_params)
        self._next_diag = 0.0
        self._next_base_status = 0.0
        self._last_reason = ""

        self.create_subscription(Twist, "cmd_vel", lambda m: self._on_cmd(m, manual=False), 10)
        self.create_subscription(Twist, "cmd_vel_teleop", lambda m: self._on_cmd(m, manual=True), 10)
        self.create_subscription(AgvStatus, "status", self._on_status, 10)
        self.pub_odom = self.create_publisher(Odometry, "odom", 10)
        self.pub_imu = self.create_publisher(Imu, "imu", qos_profile_sensor_data)
        self.pub_steer = self.create_publisher(SteeringState, "steering_state", 10)
        self.pub_batt = self.create_publisher(BatteryState, "battery", 10)
        self.pub_sonar = self.create_publisher(SonarArray, "sonar", qos_profile_sensor_data)
        self.pub_ranges = [self.create_publisher(Range, f"sonar/range_{i}", qos_profile_sensor_data)
                           for i in range(SONAR_COUNT)]
        self.pub_diag = self.create_publisher(DiagnosticArray, "/diagnostics", 10)
        self.pub_base = self.create_publisher(BaseStatus, "base_status", 10)
        self.create_service(HomeSteering, "home_steering", self._srv_home)
        self.create_service(SetBool, "motion_enable", self._srv_enable)
        self.create_service(Trigger, "clear_faults", self._srv_clear)
        self._last_imu = self._last_batt = self._last_sonar = None
        self.create_timer(1.0 / p["loop_rate_hz"], self._tick)

    # ---- parameters ------------------------------------------------------------------------------
    def _declare_params(self) -> dict[str, Any]:
        defaults: dict[str, Any] = {
            "loop_rate_hz": 50.0,
            "use_mock_hardware": True,  # legacy switch, used when `hardware` is empty
            "hardware": "",  # mock | gazebo | real | testbot; "" = mock if use_mock_hardware else real
            "drive_type": "swerve",  # swerve (AGV) | skid (test bot, docs/testbot.md)
            # hardware:=testbot: open-loop PWM through the Mega (firmware env:testbot)
            "pwm_full_duty_rpm": 100.0,  # TODO(hardware): wheel rpm at 100 % duty (calibrate, docs/testbot.md)
            "pwm_max_duty": 0.6,  # hard cap of the PWM duty (0..1)
            "pwm_min_duty": 0.0,  # duty a non-zero command starts from (motor deadband), 0 = linear
            "gz_steer_cmd_topics": ["gz/steer_left_cmd", "gz/steer_right_cmd"],
            "gz_wheel_cmd_topics": ["gz/wheel_left_cmd", "gz/wheel_right_cmd"],
            "gz_joint_states_topic": "gz/joint_states",
            "gz_steer_joints": ["steer_left_joint", "steer_right_joint"],
            "gz_wheel_joints": ["wheel_left_joint", "wheel_right_joint"],
            "serial_port": "/dev/agv_mega",
            "serial_baud": 1000000,  # firmware default; 115200 with the mega_115200 build
            "mega_boot_delay_s": 2.5,  # quiet time after opening the port: the Mega resets and its bootloader runs
            "rs485_port": "/dev/agv_rs485",
            "track_m": 0.40,  # TODO(hardware): distance between the steering axes
            "wheel_diameter_m": 0.102,
            "max_speed_m_s": 0.5,
            "max_accel_m_s2": 0.44,
            "max_yaw_rate_rad_s": 1.0,
            "max_yaw_accel_rad_s2": 1.5,
            "manual_max_speed_m_s": 0.3,
            "cmd_timeout_manual_s": 0.3,
            "cmd_timeout_auto_s": 0.5,
            "motor_max_rpm": 115.0,
            "motor_invert": [False, True],  # TODO(hardware)
            "odom_frame": "odom",
            "base_frame": "base_link",
            "sim_battery_start_pct": 80.0,  # hardware:=mock: simulated battery
            "sim_battery_charge_pct_min": 30.0,  # fast so simulated charging takes minutes, not hours
            "sim_battery_drive_drain_pct_min": 0.5,
            "battery_empty_v": 13.2,
            "battery_full_v": 16.8,
            "sonar_fov_rad": 0.26,
            "sonar_min_range_m": 0.02,
            # Calibration (fleet_api.params; the agent sets the live ones, the launch file passes the stored set).
            "odom_linear_scale": 1.0,
            "odom_angular_scale": 1.0,
            "gyro_bias_z_rad_s": 0.0,
            "motor_speed_kp": 1.0,  # TODO(hardware): M0601 speed loop gains
            "motor_speed_ki": 0.0,
            # hardware:=mock only: simulated sensor errors the calibration wizards should find
            "sim_encoder_scale": 1.0,  # reported wheel speed = true speed * this
            "sim_gyro_bias_rad_s": 0.0,
        }
        out: dict[str, Any] = {k: self.declare_parameter(k, v).value for k, v in defaults.items()}
        out["mega"] = {e.name: int(self.declare_parameter(f"mega.{e.name}", e.default).value)
                       for e in mega_config.ENTRIES}
        if not 10.0 <= out["loop_rate_hz"] <= 200.0:
            raise ValueError("loop_rate_hz must be in [10, 200]")
        if not 0.0 < out["battery_empty_v"] < out["battery_full_v"]:
            raise ValueError("battery_empty_v must be below battery_full_v")
        for name, (lo, hi) in LIVE_PARAMS.items():
            if not lo <= float(out[name]) <= hi:
                raise ValueError(f"{name} must be in [{lo}, {hi}]")
        if not 0.5 <= out["sim_encoder_scale"] <= 1.5 or abs(out["sim_gyro_bias_rad_s"]) > 0.2:
            raise ValueError("sim_encoder_scale must be in [0.5, 1.5] and |sim_gyro_bias_rad_s| <= 0.2")
        if len(out["motor_invert"]) != 2:
            raise ValueError("motor_invert needs two entries")
        if not out["hardware"]:
            out["hardware"] = "mock" if out["use_mock_hardware"] else "real"  # TODO(hardware): real once M0601 exists
        if out["hardware"] not in ("mock", "gazebo", "real", "testbot"):
            raise ValueError("hardware must be mock, gazebo, real or testbot")
        if out["hardware"] == "testbot" and out["drive_type"] != "skid":
            raise ValueError("hardware=testbot needs drive_type=skid")
        PwmParams(full_duty_rpm=out["pwm_full_duty_rpm"], max_duty=out["pwm_max_duty"],
                  min_duty=out["pwm_min_duty"])  # validates the PWM parameters
        return out

    def _now(self) -> float:
        """Driver time: the monotonic clock on the robot; simulation time under Gazebo (use_sim_time), so wheel
        commands, odometry and the timeouts all run on the simulated clock."""
        if self.get_parameter("use_sim_time").value:
            return float(self.get_clock().now().nanoseconds) * 1e-9
        return time.monotonic()

    def _apply_live(self, values: dict[str, Any]) -> None:
        odom = self.driver.odom
        odom.linear_scale = float(values.get("odom_linear_scale", odom.linear_scale))
        odom.angular_scale = float(values.get("odom_angular_scale", odom.angular_scale))
        if "gyro_bias_z_rad_s" in values:
            self.p["gyro_bias_z_rad_s"] = float(values["gyro_bias_z_rad_s"])
        if "motor_speed_kp" in values or "motor_speed_ki" in values:
            self.p.update({k: float(v) for k, v in values.items() if k in ("motor_speed_kp", "motor_speed_ki")})
            set_gains = getattr(self.driver.bus, "set_gains", None)
            try:
                if set_gains is not None:
                    set_gains(self.p["motor_speed_kp"], self.p["motor_speed_ki"])
            except NotImplementedError:
                self.get_logger().warn("hub motor gains not sent: TODO(hardware) M0601 protocol")

    def _on_set_params(self, params: list[Parameter]) -> SetParametersResult:
        """Live calibration values from the agent (fleet_api.params). Everything else applies at the next start."""
        changes: dict[str, float] = {}
        for prm in params:
            if prm.name == "use_sim_time":
                continue
            if prm.name not in LIVE_PARAMS:
                return SetParametersResult(successful=False, reason=f"{prm.name} applies at the next start")
            lo, hi = LIVE_PARAMS[prm.name]
            v = prm.value
            if not isinstance(v, int | float) or isinstance(v, bool) or not lo <= float(v) <= hi:
                return SetParametersResult(successful=False, reason=f"{prm.name} must be a number in [{lo}, {hi}]")
            changes[prm.name] = float(v)
        if changes:
            self._apply_live(changes)
            self.get_logger().info("calibration applied: " + ", ".join(f"{k}={v:g}" for k, v in changes.items()))
        return SetParametersResult(successful=True)

    # ---- callbacks -------------------------------------------------------------------------------
    def _on_cmd(self, msg: Twist, manual: bool) -> None:
        self.driver.command(msg.linear.x, msg.linear.y, msg.angular.z, manual, self._now())

    def _on_dock_contact(self, msg: Bool) -> None:
        if self._mock_mega is not None and self._mock_mega.battery is not None:
            self._mock_mega.battery.charging = bool(msg.data)

    def _on_status(self, msg: AgvStatus) -> None:
        self.driver.agv_state = int(msg.state.value)

    def _srv_home(self, req: HomeSteering.Request, res: HomeSteering.Response) -> HomeSteering.Response:
        if not self.driver.link.ready:
            res.ok, res.message = False, f"mega link {self.driver.link.state.value}"
        else:
            self.driver.link.home(req.module_mask or 0b11)
            res.ok, res.message = True, "homing requested"
        return res

    def _srv_enable(self, req: SetBool.Request, res: SetBool.Response) -> SetBool.Response:
        if req.data:
            self.driver.link.request_enable(True)
            res.success, res.message = True, "enable requested (the Mega closes the contactor only if safe)"
        else:
            self.driver.soft_stop()
            res.success, res.message = True, "motion disabled"
        return res

    def _srv_clear(self, req: Trigger.Request, res: Trigger.Response) -> Trigger.Response:
        self.driver.link.clear_faults()
        res.success, res.message = True, "fault clear sent; motion needs a new enable"
        return res

    # ---- loop ------------------------------------------------------------------------------------
    def _tick(self) -> None:
        now = self._now()
        if self._gz is not None:
            self._gz.before_step()
        snap = self.driver.step(now)
        if self._gz is not None:
            self._gz.after_step()
        if self._mock_mega is not None:
            self._mock_mega.speed_m_s = math.hypot(snap.odom.vx_m_s, snap.odom.vy_m_s)
        stamp = self.get_clock().now().to_msg()
        wz_true = snap.odom.wz_rad_s
        if self._truth is not None and self._mock_bus is not None and self.pub_truth is not None:
            e = self._mock_bus.encoder_scale
            wheels = (snap.wheel_speed_measured_m_s[0] / e, snap.wheel_speed_measured_m_s[1] / e)
            dt = 0.0 if self._truth_last is None else now - self._truth_last
            self._truth_last = now
            truth = self._truth.update(modules_from(snap.steer_measured_rad, wheels), dt)
            wz_true = truth.wz_rad_s
            self._publish_odom_msg(self.pub_truth, truth, stamp)
        if self._mock_mega is not None:  # simulated gyro = true yaw rate (+ simulated bias)
            gyro = (wz_true + float(self.p["sim_gyro_bias_rad_s"])) / CDEG_TO_RAD
            self._mock_mega.gyro_z_cdeg_s = max(-32768, min(32767, round(gyro)))
        self._publish_odom(snap, stamp)
        self._publish_steering(snap, stamp)
        link = self.driver.link
        if link.imu is not None and link.imu is not self._last_imu:
            self._last_imu = link.imu
            self._publish_imu(stamp)
        if link.battery is not None and link.battery is not self._last_batt:
            self._last_batt = link.battery
            self._publish_battery(stamp)
        if link.sonar is not None and link.sonar is not self._last_sonar:
            self._last_sonar = link.sonar
            self._publish_sonar(stamp)
        log = self.get_logger()
        for entry in link.drain_logs():
            (log.error if entry.level >= 3 else log.warn if entry.level == 2 else log.info)(f"mega: {entry.text}")
        if snap.blocked_reason != self._last_reason:
            self._last_reason = snap.blocked_reason
            self.get_logger().info(f"motion {'allowed' if snap.motion_allowed else 'blocked: ' + snap.blocked_reason}")
        if now >= self._next_base_status:
            self._next_base_status = now + BASE_STATUS_PERIOD_S
            self._publish_base_status(snap, stamp, now)
        if now >= self._next_diag:
            self._next_diag = now + DIAG_PERIOD_S
            self._publish_diag(snap, stamp)

    def _publish_odom(self, snap: BaseSnapshot, stamp: Any) -> None:
        self._publish_odom_msg(self.pub_odom, snap.odom, stamp)

    def _publish_odom_msg(self, pub: Any, o: Any, stamp: Any) -> None:
        msg = Odometry()
        msg.header.stamp = stamp
        msg.header.frame_id = self.p["odom_frame"]
        msg.child_frame_id = self.p["base_frame"]
        msg.pose.pose.position.x, msg.pose.pose.position.y = o.x_m, o.y_m
        q = _yaw_to_quat(o.yaw_rad)
        (msg.pose.pose.orientation.x, msg.pose.pose.orientation.y,
         msg.pose.pose.orientation.z, msg.pose.pose.orientation.w) = q
        msg.twist.twist.linear.x, msg.twist.twist.linear.y = o.vx_m_s, o.vy_m_s
        msg.twist.twist.angular.z = o.wz_rad_s
        for i in (0, 7, 35):
            msg.pose.covariance[i] = ODOM_POSE_VAR
            msg.twist.covariance[i] = ODOM_TWIST_VAR
        for i in (14, 21, 28):  # z, roll, pitch: not observed
            msg.pose.covariance[i] = msg.twist.covariance[i] = 1e6
        pub.publish(msg)

    def _publish_steering(self, snap: BaseSnapshot, stamp: Any) -> None:
        msg = SteeringState()
        msg.header.stamp = stamp
        msg.angle_rad = [float(a) for a in snap.steer_measured_rad]
        msg.target_rad = [float(a) for a in snap.output.steer_target_rad]
        st = self.driver.link.status
        msg.homing_state = list(st.homing_state) if st is not None else [0, 0]
        g = self.driver.core.p.geometry
        msg.wheel_speed_rpm = [float(g.speed_to_rpm(v)) for v in snap.wheel_speed_measured_m_s]
        self.pub_steer.publish(msg)

    def _publish_imu(self, stamp: Any) -> None:
        imu = self.driver.link.imu
        assert imu is not None
        msg = Imu()
        msg.header.stamp = stamp
        msg.header.frame_id = "imu_link"
        msg.orientation_covariance[0] = -1.0  # MPU6050 raw: no orientation estimate
        msg.linear_acceleration.x, msg.linear_acceleration.y, msg.linear_acceleration.z = (
            a * G_M_S2 / 1000.0 for a in imu.accel_mg)
        msg.angular_velocity.x, msg.angular_velocity.y, msg.angular_velocity.z = (
            w * CDEG_TO_RAD for w in imu.gyro_cdeg_s)
        msg.angular_velocity.z -= float(self.p["gyro_bias_z_rad_s"])  # calibrated offset (imu wizard)
        for i in (0, 4, 8):
            msg.angular_velocity_covariance[i] = IMU_GYRO_VAR
            msg.linear_acceleration_covariance[i] = IMU_ACCEL_VAR
        self.pub_imu.publish(msg)

    def _publish_battery(self, stamp: Any) -> None:
        b = self.driver.link.battery
        assert b is not None
        msg = BatteryState()
        msg.header.stamp = stamp
        msg.voltage = b.voltage_mv / 1000.0
        msg.current = b.current_ma / 1000.0
        lo, hi = self.p["battery_empty_v"], self.p["battery_full_v"]
        msg.percentage = float(min(1.0, max(0.0, (msg.voltage - lo) / (hi - lo))))
        msg.power_supply_technology = BatteryState.POWER_SUPPLY_TECHNOLOGY_LIPO
        msg.present = True
        self.pub_batt.publish(msg)

    def _publish_sonar(self, stamp: Any) -> None:
        s = self.driver.link.sonar
        assert s is not None
        max_m = self.driver.link.config[mega_config.BY_NAME["sonar_max_range_mm"].key] / 1000.0
        ranges = [math.inf if r == SONAR_NO_ECHO else r / 1000.0 for r in s.range_mm]
        arr = SonarArray()
        arr.header.stamp = stamp
        arr.header.frame_id = self.p["base_frame"]
        arr.range_m = ranges
        arr.min_range_m = float(self.p["sonar_min_range_m"])
        arr.max_range_m = float(max_m)
        self.pub_sonar.publish(arr)
        for i, r in enumerate(ranges):
            m = Range()
            m.header.stamp = stamp
            m.header.frame_id = f"sonar_{i}_link"
            m.radiation_type = Range.ULTRASOUND
            m.field_of_view = float(self.p["sonar_fov_rad"])
            m.min_range = float(self.p["sonar_min_range_m"])
            m.max_range = float(max_m)
            # No echo -> max_range on the Range topics: Nav2's collision monitor treats +inf as an invalid source
            # and stops the robot, while max_range lies far outside its zones and the costmap range layer clears
            # on it (clear_on_max_reading). SonarArray keeps +inf (REP 117).
            m.range = float(max_m) if math.isinf(r) else r
            self.pub_ranges[i].publish(m)

    _LINK_CODES: ClassVar[dict[LinkState, int]] = {
        LinkState.HELLO: BaseStatus.LINK_HELLO, LinkState.CONFIG: BaseStatus.LINK_CONFIG,
        LinkState.READY: BaseStatus.LINK_READY, LinkState.FAULT: BaseStatus.LINK_FAULT,
    }

    def _publish_base_status(self, snap: BaseSnapshot, stamp: Any, now: float) -> None:
        link = self.driver.link
        st = link.status
        msg = BaseStatus()
        msg.header.stamp = stamp
        msg.link_state = self._LINK_CODES[link.state]
        msg.status_fresh = link.status_fresh(now)
        msg.link_fault_reason = link.fault_reason
        if st is not None:
            msg.contactor_closed = bool(st.contactor_closed)
            msg.fault_bits = int(st.fault_bits)
            msg.estop_inputs = int(st.estop_inputs)
            msg.bumpers = int(st.bumpers)
            msg.homing_state = [int(h) for h in st.homing_state]
        msg.enable_requested = link.enable_requested
        msg.motion_allowed = snap.motion_allowed
        msg.blocked_reason = snap.blocked_reason
        msg.motor_faults = [int(f) & 0xFF for f in snap.motor_faults]
        msg.cmd_source = snap.output.source.value
        msg.rx_crc_errors = link.decoder.stats.crc_errors
        msg.resyncs = link.stats.resyncs
        self.pub_base.publish(msg)

    def _publish_diag(self, snap: BaseSnapshot, stamp: Any) -> None:
        link = self.driver.link
        st = link.status
        d = DiagnosticStatus()
        d.name = f"{self.get_namespace().strip('/') or 'agv'}/base_driver"
        d.hardware_id = "agv_mega"
        if link.state.value == "fault":
            d.level, d.message = DiagnosticStatus.ERROR, link.fault_reason
        elif not snap.motion_allowed:
            d.level, d.message = DiagnosticStatus.WARN, snap.blocked_reason
        else:
            d.level, d.message = DiagnosticStatus.OK, "motion allowed"
        values = {
            "link_state": link.state.value,
            "fault_bits": f"0x{st.fault_bits:08x}" if st else "n/a",
            "contactor_closed": str(bool(st.contactor_closed)) if st else "n/a",
            "crc_errors_rx": str(link.decoder.stats.crc_errors),
            "format_errors_rx": str(link.decoder.stats.format_errors),
            "mega_crc_errors": str(st.crc_errors) if st else "n/a",
            "resyncs": str(link.stats.resyncs),
            "motor_faults": ",".join(str(int(f)) for f in snap.motor_faults),
            "cmd_source": snap.output.source.value,
        }
        d.values = [KeyValue(key=k, value=v) for k, v in values.items()]
        arr = DiagnosticArray()
        arr.header.stamp = stamp
        arr.status = [d]
        self.pub_diag.publish(arr)

    def destroy_node(self) -> None:
        self.driver.close()
        super().destroy_node()


def main(args: list[str] | None = None) -> None:
    rclpy.init(args=args)
    node = BaseDriverNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
