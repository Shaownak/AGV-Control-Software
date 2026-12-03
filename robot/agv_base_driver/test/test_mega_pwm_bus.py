import math

import pytest

from agv_base_driver.mega_pwm_bus import MegaPwmBus, PwmParams, duty_to_rpm, rpm_to_duty


class Sink:
    def __init__(self) -> None:
        self.duty: tuple[int, int] = (0, 0)

    def set_wheel_duty(self, duty_permille: tuple[int, int]) -> None:
        self.duty = duty_permille


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def test_duty_mapping_linear_capped_and_inverse() -> None:
    p = PwmParams(full_duty_rpm=200.0, max_duty=0.5)
    assert rpm_to_duty(50.0, p) == pytest.approx(0.25)
    assert rpm_to_duty(-50.0, p) == pytest.approx(-0.25)
    assert rpm_to_duty(1000.0, p) == pytest.approx(0.5)  # capped
    assert rpm_to_duty(float("nan"), p) == 0.0
    assert rpm_to_duty(0.0, p) == 0.0
    assert duty_to_rpm(0.25, p) == pytest.approx(50.0)


def test_min_duty_deadband() -> None:
    p = PwmParams(full_duty_rpm=100.0, max_duty=0.8, min_duty=0.2)
    assert rpm_to_duty(1e-6, p) == 0.0  # zero stays zero
    assert rpm_to_duty(50.0, p) == pytest.approx(0.6)
    assert duty_to_rpm(rpm_to_duty(50.0, p), p) == pytest.approx(50.0)


@pytest.mark.parametrize("kw", [{"full_duty_rpm": 0.0}, {"max_duty": 1.5}, {"min_duty": 0.7, "max_duty": 0.6}])
def test_params_validated(kw: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        PwmParams(**kw)


def test_bus_needs_enable_and_reports_open_loop_speed() -> None:
    sink, clk = Sink(), Clock()
    bus = MegaPwmBus(sink, PwmParams(full_duty_rpm=100.0, max_duty=1.0), clock=clk)
    bus.open()
    bus.set_speed(0, 50.0)
    assert sink.duty == (0, 0)  # not enabled -> no duty
    bus.enable(0)
    bus.enable(1)
    bus.set_speed(0, 50.0)
    bus.set_speed(1, -25.0)
    assert sink.duty == (500, -250)
    clk.t = 1.2
    fb = bus.get_feedback(0)
    assert fb.speed_rpm == pytest.approx(50.0)
    assert fb.position_rev == pytest.approx(1.0)  # 50 rpm for 1.2 s
    bus.disable(1)
    assert sink.duty == (500, 0)
    bus.close()
    assert sink.duty == (0, 0)
    with pytest.raises(ValueError):
        bus.enable(2)
    assert math.isclose(bus.get_feedback(1).speed_rpm, 0.0)
