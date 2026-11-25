"""The Gazebo hardware layer with a tiny stand-in for the physics (joints follow their commands)."""

import math

import pytest

from agv_base_driver.arduino_link import ArduinoLink
from agv_base_driver.core import DriverCore
from agv_base_driver.driver import BaseDriver
from agv_base_driver.gazebo_hw import GazeboHubMotorBus, GazeboMega
from agv_base_driver.hub_motor_bus import BusParams


class Clock:
    def __init__(self) -> None:
        self.t = 10.0

    def __call__(self) -> float:
        return self.t


class FakePhysics:
    """Steer joints track the position command; wheels track the velocity command."""

    def __init__(self) -> None:
        self.steer = [0.0, 0.0]
        self.wheel = [0.0, 0.0]

    def step(self, mega: GazeboMega, bus: GazeboHubMotorBus) -> None:
        self.steer = list(mega.steering_command_rad())
        self.wheel = list(bus.wheel_commands())
        mega.set_measured(*self.steer)
        bus.set_measured(*self.wheel)


def make() -> tuple[BaseDriver, GazeboMega, GazeboHubMotorBus, Clock, FakePhysics]:
    clk = Clock()
    mega = GazeboMega(clock=clk)
    params = BusParams()
    bus = GazeboHubMotorBus(mega, params, clock=clk)
    drv = BaseDriver(DriverCore(), ArduinoLink(mega, clock=clk), bus, params)
    return drv, mega, bus, clk, FakePhysics()


def run(drv, mega, bus, clk, phys, seconds, cmd=None):  # type: ignore[no-untyped-def]
    snap = None
    for _ in range(round(seconds / 0.02)):
        clk.t += 0.02
        if cmd is not None:
            drv.command(*cmd, False, clk.t)
        snap = drv.step(clk.t)
        phys.step(mega, bus)
    return snap


def test_drives_wheel_joints_only_with_contactor_closed() -> None:
    drv, mega, bus, clk, phys = make()
    run(drv, mega, bus, clk, phys, 1.6, (0.3, 0.0, 0.0))
    assert bus.wheel_commands() == (0.0, 0.0)  # homed but not enabled: no motor power
    drv.link.request_enable(True)
    snap = run(drv, mega, bus, clk, phys, 3.0, (0.3, 0.0, 0.0))
    assert snap.motion_allowed
    left, right = bus.wheel_commands()
    assert left == pytest.approx(0.3 / 0.051, rel=1e-3) and right == pytest.approx(left)  # both wheels forward
    assert snap.wheel_speed_measured_m_s[0] == pytest.approx(0.3, rel=1e-3)
    assert snap.odom.x_m > 0.5


def test_steering_follows_rate_limited_setpoint_and_estop_holds() -> None:
    drv, mega, bus, clk, phys = make()
    run(drv, mega, bus, clk, phys, 1.6)
    drv.link.request_enable(True)
    run(drv, mega, bus, clk, phys, 0.2, (0.0, 0.2, 0.0))  # sideways: modules turn to 90 deg
    first = phys.steer[0]
    assert 0 < first < math.pi / 2  # moving at steer_max_rate (180 deg/s), not jumping
    run(drv, mega, bus, clk, phys, 1.0, (0.0, 0.2, 0.0))
    assert phys.steer == pytest.approx([math.pi / 2, math.pi / 2], abs=1e-3)
    mega.press_estop()
    run(drv, mega, bus, clk, phys, 0.1, (0.3, 0.0, 0.0))
    assert bus.wheel_commands() == (0.0, 0.0) and not mega.contactor
    held = list(phys.steer)
    run(drv, mega, bus, clk, phys, 0.5, (0.3, 0.0, 0.0))
    assert phys.steer == held  # steppers disabled under E-stop


def test_bus_checks() -> None:
    mega = GazeboMega()
    bus = GazeboHubMotorBus(mega)
    with pytest.raises(RuntimeError):
        bus.enable(0)
    bus.open()
    bus.set_speed(0, 50.0)  # not enabled -> ignored
    mega.contactor = True
    assert bus.wheel_commands() == (0.0, 0.0)
    bus.enable(0)
    bus.enable(1)
    bus.set_speed(0, 500.0)  # clamped to max rpm
    bus.set_speed(1, -60.0)  # right motor is mounted inverted: -60 motor rpm = wheel forward
    left, right = bus.wheel_commands()
    assert left == pytest.approx(115 * 2 * math.pi / 60) and right == pytest.approx(60 * 2 * math.pi / 60)
