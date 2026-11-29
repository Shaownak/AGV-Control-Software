import pytest

from agv_base_driver.mock_arduino import MockArduino
from agv_base_driver.protocol import Battery, FrameDecoder
from agv_base_driver.sim_battery import SimBattery


def test_drains_with_driving_and_charges_on_contacts() -> None:
    b = SimBattery(soc_pct=50.0)
    b.step(60.0, 0.0)
    assert b.soc_pct == pytest.approx(50.0 - 0.05) and b.current_ma == -800
    b.step(60.0, 0.5)
    assert b.soc_pct == pytest.approx(50.0 - 0.05 - 0.55) and b.current_ma == -4800
    b.charging = True
    b.step(60.0, 0.0)
    assert b.soc_pct == pytest.approx(59.4) and b.current_ma == 5000
    assert b.voltage_mv == round(13200 + 3600 * 0.594)
    b.step(3600.0, 0.0)
    assert b.soc_pct == 100.0 and b.current_ma < 0  # full: no charging current any more
    with pytest.raises(ValueError):
        SimBattery(soc_pct=120.0)


def test_mock_mega_reports_the_model() -> None:
    t = [0.0]
    mega = MockArduino(clock=lambda: t[0])
    mega.battery = SimBattery(soc_pct=20.0, charging=True)
    mega.read()
    t[0] = 30.0
    raw = mega.read()
    assert mega.battery.soc_pct == pytest.approx(25.0) and mega.battery_mv == mega.battery.voltage_mv
    frames = [pkt.decode() for pkt in FrameDecoder().feed(raw)]
    batt = [m for m in frames if isinstance(m, Battery)]
    assert batt and batt[-1].current_ma == 5000 and batt[-1].voltage_mv == mega.battery.voltage_mv
