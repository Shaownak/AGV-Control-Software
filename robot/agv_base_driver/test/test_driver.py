import pytest

from agv_base_driver.arduino_link import ArduinoLink
from agv_base_driver.core import DriverCore
from agv_base_driver.driver import BaseDriver, BaseSnapshot
from agv_base_driver.hub_motor_bus import BusParams, MockHubMotorBus, MotorFault
from agv_base_driver.mock_arduino import MockArduino
from agv_base_driver.protocol import Heartbeat


class Clock:
    def __init__(self) -> None:
        self.t = 50.0

    def __call__(self) -> float:
        return self.t


def make() -> tuple[BaseDriver, MockArduino, MockHubMotorBus, Clock]:
    clk = Clock()
    mega = MockArduino(clock=clk)
    params = BusParams()
    bus = MockHubMotorBus(params, tau_s=0.05, clock=clk)
    drv = BaseDriver(DriverCore(), ArduinoLink(mega, clock=clk), bus, params)
    return drv, mega, bus, clk


def run(drv: BaseDriver, clk: Clock, seconds: float, cmd: tuple[float, float, float] | None = None,
        manual: bool = False) -> BaseSnapshot:
    snap = None
    for _ in range(round(seconds / 0.02)):
        clk.t += 0.02
        if cmd is not None:
            drv.command(*cmd, manual, clk.t)
        snap = drv.step(clk.t)
    assert snap is not None
    return snap


def ready(drv: BaseDriver, clk: Clock) -> None:
    run(drv, clk, 1.6)  # handshake + mock homing
    drv.link.request_enable(True)
    run(drv, clk, 0.1)


def test_blocked_until_homed_and_enabled() -> None:
    drv, _, _, clk = make()
    snap = run(drv, clk, 0.5, (0.3, 0.0, 0.0))
    assert not snap.motion_allowed and snap.blocked_reason == "steering not homed"
    assert snap.output.wheel_speed_m_s == (0.0, 0.0)
    run(drv, clk, 1.2)
    snap = run(drv, clk, 0.1, (0.3, 0.0, 0.0))
    assert snap.blocked_reason == "contactor open"


def test_drives_forward_and_odometry_follows() -> None:
    drv, _, bus, clk = make()
    ready(drv, clk)
    snap = run(drv, clk, 3.0, (0.3, 0.0, 0.0))
    assert snap.motion_allowed
    assert snap.wheel_speed_measured_m_s[0] == pytest.approx(0.3, abs=0.01)
    assert snap.wheel_speed_measured_m_s[1] == pytest.approx(0.3, abs=0.01)
    assert bus.get_feedback(1).speed_rpm < 0  # right motor mounted inverted (BusParams.invert)
    assert 0.6 < snap.odom.x_m < 0.9 and abs(snap.odom.y_m) < 1e-6


def test_sideways_motion_waits_for_steering() -> None:
    drv, mega, _, clk = make()
    ready(drv, clk)
    snap = run(drv, clk, 0.1, (0.0, 0.2, 0.0))
    assert snap.output.alignment < 0.5  # wheels still turning: little or no speed
    snap = run(drv, clk, 2.0, (0.0, 0.2, 0.0))
    assert mega.angle_cdeg == pytest.approx([9000, 9000], abs=1)
    assert snap.odom.vy_m_s == pytest.approx(0.2, abs=0.01)


def test_heartbeat_reports_commanded_velocity() -> None:
    drv, mega, _, clk = make()
    ready(drv, clk)
    run(drv, clk, 2.0, (0.25, 0.0, 0.0))
    hb = mega.last_heartbeat
    assert isinstance(hb, Heartbeat) and hb.vx_mm_s == 250


def test_cmd_timeout_stops_wheels() -> None:
    drv, _, _, clk = make()
    ready(drv, clk)
    run(drv, clk, 2.0, (0.3, 0.0, 0.0))
    snap = run(drv, clk, 0.52)  # autonomous timeout is 500 ms
    assert snap.output.wheel_speed_m_s == (0.0, 0.0)


def test_contactor_trip_and_motor_fault_block_motion() -> None:
    drv, mega, bus, clk = make()
    ready(drv, clk)
    run(drv, clk, 1.0, (0.3, 0.0, 0.0))
    mega.press_bumper(0b0001)
    snap = run(drv, clk, 0.1, (0.3, 0.0, 0.0))
    assert snap.blocked_reason == "contactor open" and snap.output.wheel_speed_m_s == (0.0, 0.0)
    mega.press_bumper(0)
    drv.link.clear_faults()
    drv.link.request_enable(True)
    run(drv, clk, 0.1)
    bus.inject_fault(0, MotorFault.OVERTEMP)
    snap = run(drv, clk, 0.1, (0.3, 0.0, 0.0))
    assert snap.blocked_reason == "hub motor fault"


def test_soft_stop_drops_commands_and_enable() -> None:
    drv, mega, _, clk = make()
    ready(drv, clk)
    run(drv, clk, 1.0, (0.3, 0.0, 0.0))
    drv.soft_stop()
    snap = run(drv, clk, 0.1)
    assert not mega.contactor and snap.output.wheel_speed_m_s == (0.0, 0.0)
