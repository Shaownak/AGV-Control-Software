import pytest

from agv_base_driver.hub_motor_bus import BusParams, M0601Bus, MockHubMotorBus, MotorFault, clamp_rpm


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def make() -> tuple[MockHubMotorBus, Clock]:
    clk = Clock()
    bus = MockHubMotorBus(tau_s=0.1, clock=clk)
    bus.open()
    return bus, clk


def test_speed_follows_target_and_position_integrates() -> None:
    bus, clk = make()
    bus.enable(0)
    bus.set_speed(0, 60.0)
    for _ in range(100):
        clk.t += 0.01
        fb = bus.get_feedback(0)
    assert fb.speed_rpm == pytest.approx(60.0, rel=1e-3)
    assert 0.8 < fb.position_rev < 1.0  # ~1 s at up to 1 rev/s, minus the ramp
    assert fb.faults == MotorFault.NONE


def test_disabled_motor_ignores_speed() -> None:
    bus, clk = make()
    bus.set_speed(1, 50.0)
    clk.t += 1.0
    assert bus.get_feedback(1).speed_rpm == 0.0


def test_speed_clamped_to_max_rpm() -> None:
    assert clamp_rpm(500.0, 115.0) == 115.0
    assert clamp_rpm(float("nan"), 115.0) == 0.0
    bus, clk = make()
    bus.enable(0)
    bus.set_speed(0, 1000.0)
    clk.t += 5.0
    assert bus.get_feedback(0).speed_rpm == pytest.approx(115.0, rel=1e-3)
    with pytest.raises(ValueError):
        BusParams(max_rpm=200.0)


def test_fault_stops_motor() -> None:
    bus, clk = make()
    bus.enable(0)
    bus.set_speed(0, 80.0)
    clk.t += 2.0
    bus.get_feedback(0)
    bus.inject_fault(0, MotorFault.OVERCURRENT)
    clk.t += 2.0
    fb = bus.get_feedback(0)
    assert fb.faults & MotorFault.OVERCURRENT
    assert abs(fb.speed_rpm) < 1.0


def test_requires_open_and_valid_id() -> None:
    bus = MockHubMotorBus()
    with pytest.raises(RuntimeError):
        bus.enable(0)
    bus.open()
    with pytest.raises(ValueError):
        bus.enable(5)


def test_m0601_stub_refuses_to_run() -> None:
    with pytest.raises(NotImplementedError, match="TODO\\(hardware\\)"):
        M0601Bus().open()


def test_gain_speeds_up_the_simulated_response_and_encoder_error_scales_feedback() -> None:
    times = []
    for kp in (1.0, 2.0):
        bus, clk = make()
        bus.set_gains(kp, 0.0)
        bus.enable(0)
        bus.set_speed(0, 60.0)
        t = 0.0
        while bus.get_feedback(0).speed_rpm < 0.9 * 60.0:
            clk.t += 0.005
            t += 0.005
        times.append(t)
    assert times[1] == pytest.approx(times[0] / 2, rel=0.1)
    with pytest.raises(ValueError):
        bus.set_gains(-1.0, 0.0)
    bus, clk = make()
    bus.encoder_scale = 1.05
    bus.enable(0)
    bus.set_speed(0, 60.0)
    clk.t += 2.0
    assert bus.get_feedback(0).speed_rpm == pytest.approx(63.0, rel=1e-3)
    assert bus.true_speed_rpm(0) == pytest.approx(60.0, rel=1e-3)
