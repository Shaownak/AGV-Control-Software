import re
from pathlib import Path

import pytest

from agv_base_driver import mega_config
from agv_base_driver.arduino_link import ArduinoLink, LinkState
from agv_base_driver.mock_arduino import MockArduino
from agv_base_driver.protocol import HOMED, Heartbeat, Hello, HomeRequest, MotionEnable, SteerTarget

FIRMWARE_CONFIG = Path(__file__).resolve().parents[3] / "firmware/agv_mega/lib/fcs_logic/src/fcs_config.cpp"


class Clock:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t


def run(link: ArduinoLink, clk: Clock, seconds: float, dt: float = 0.01) -> None:
    for _ in range(round(seconds / dt)):
        clk.t += dt
        link.poll()


def make(**kw: object) -> tuple[ArduinoLink, MockArduino, Clock]:
    clk = Clock()
    mega = MockArduino(clock=clk, **kw)  # type: ignore[arg-type]
    return ArduinoLink(mega, clock=clk), mega, clk


def test_startup_sequence_reaches_ready_and_homes() -> None:
    link, mega, clk = make()
    run(link, clk, 0.1)
    assert link.state is LinkState.READY
    assert mega.config_valid
    assert any(isinstance(m, HomeRequest) for m in mega.received)
    run(link, clk, 1.5)
    assert link.status is not None and tuple(link.status.homing_state) == (HOMED, HOMED)
    hbs = [m for m in mega.received if isinstance(m, Heartbeat)]
    assert 25 <= len(hbs) <= 35  # 20 Hz over ~1.6 s
    assert link.battery is not None and link.sonar is not None and link.imu is not None


def test_enable_only_after_homing_and_steering_follows() -> None:
    link, mega, clk = make()
    run(link, clk, 0.1)
    link.request_enable(True)  # ignored by the Mega: still homing
    run(link, clk, 1.5)
    assert not mega.contactor
    link.request_enable(False)
    link.request_enable(True)
    link.set_steer((4500, -4500))
    run(link, clk, 1.0)
    assert mega.contactor
    assert link.status is not None and link.status.steer_angle_cdeg == (4500, -4500)
    assert sum(isinstance(m, SteerTarget) for m in mega.received) >= 5  # re-sent periodically


def test_heartbeat_loss_opens_contactor_and_drops_enable_request() -> None:
    link, mega, clk = make()
    run(link, clk, 1.6)
    link.request_enable(True)
    run(link, clk, 0.1)
    assert mega.contactor
    clk.t += 0.3  # driver loop stalled: no heartbeats
    mega.read()
    assert not mega.contactor
    run(link, clk, 0.2)
    assert not link.enable_requested  # no silent re-enable after a trip
    # recovery needs a FAULT_CLEAR and a new explicit enable
    link.clear_faults()
    link.request_enable(True)
    run(link, clk, 0.1)
    assert mega.contactor


def test_estop_trips_and_enable_ignored_while_pressed() -> None:
    link, mega, clk = make()
    run(link, clk, 1.6)
    link.request_enable(True)
    run(link, clk, 0.1)
    mega.press_estop()
    run(link, clk, 0.05)
    assert not mega.contactor and link.status is not None and link.status.fault_bits & 1
    link.clear_faults()
    link.request_enable(True)
    run(link, clk, 0.1)
    assert not mega.contactor
    assert [m.enable for m in mega.received if isinstance(m, MotionEnable)][-1] == 1


def test_protocol_mismatch_faults_and_sends_no_heartbeat() -> None:
    link, mega, clk = make(protocol_version=9)
    run(link, clk, 0.5)
    assert link.state is LinkState.FAULT and "protocol" in link.fault_reason
    assert not any(isinstance(m, Heartbeat) for m in mega.received)


def test_rejected_config_faults() -> None:
    clk = Clock()
    mega = MockArduino(clock=clk)
    cfg = mega_config.resolve({})
    cfg[99] = 1  # unknown key
    link = ArduinoLink(mega, config=cfg, clock=clk)
    run(link, clk, 0.2)
    assert link.state is LinkState.FAULT and "99" in link.fault_reason


def test_status_timeout_and_mega_reset_restart_handshake() -> None:
    link, mega, clk = make()
    run(link, clk, 0.2)
    mega.connected = False
    run(link, clk, 0.7)
    assert link.state is LinkState.HELLO
    mega.connected = True
    run(link, clk, 0.5)
    assert link.state is LinkState.READY
    resyncs = link.stats.resyncs
    run(link, clk, 1.5)
    mega.reset()
    run(link, clk, 0.5)
    assert link.stats.resyncs == resyncs + 1 and link.state is LinkState.READY


def test_config_resolve_validation_and_crc() -> None:
    assert mega_config.config_crc(mega_config.resolve({})) == mega_config.config_crc(
        {e.key: e.default for e in mega_config.ENTRIES})
    assert mega_config.resolve({"sonar_stop_mm": 400})[8] == 400
    with pytest.raises(ValueError):
        mega_config.resolve({"sonar_stop_mm": 10})
    with pytest.raises(ValueError):
        mega_config.resolve({"steer_min_cdeg": 0, "steer_max_cdeg": 0})
    with pytest.raises(ValueError):
        mega_config.resolve({"no_such_key": 1})


@pytest.mark.skipif(not FIRMWARE_CONFIG.exists(), reason="firmware sources not in this checkout")
def test_config_table_matches_firmware() -> None:
    src = FIRMWARE_CONFIG.read_text()
    rows = re.findall(r"\{kCfg\w+(?: \+ \d)?,\s*(-?\d+),\s*(-?\d+),\s*(-?\d+),\s*(true|false),\s*(true|false)\}", src)
    assert len(rows) == len(mega_config.ENTRIES)
    for e, (lo, hi, d, req, lock) in zip(mega_config.ENTRIES, rows, strict=True):
        assert (e.min, e.max, e.default, e.required, e.locked_when_enabled) == (
            int(lo), int(hi), int(d), req == "true", lock == "true"), e.name


def test_wheel_duty_sent_only_for_the_test_bot_and_resent() -> None:
    link, mega, clk = make()
    run(link, clk, 1.0)
    assert link.ready and mega.wheel_duty_frames == 0  # AGV: never sent
    link.set_wheel_duty((250, -250))
    run(link, clk, 1.0)
    assert mega.wheel_duty == (250, -250)
    assert 18 <= mega.wheel_duty_frames <= 22  # every 50 ms, inside the Mega's 200 ms timeout


def test_boot_delay_keeps_quiet_while_the_mega_bootloader_runs() -> None:
    clk = Clock()
    mega = MockArduino(clock=clk)
    link = ArduinoLink(mega, clock=clk, boot_delay_s=2.5)
    run(link, clk, 2.4)
    assert mega.received == []  # nothing sent: a real Mega would stay in its bootloader
    run(link, clk, 0.3)
    assert link.state is LinkState.READY
    link._restart("test")  # after a link restart the Mega may have reset again: quiet again
    n = len(mega.received)
    run(link, clk, 2.0)
    assert len([m for m in mega.received[n:] if isinstance(m, Hello)]) == 0
    run(link, clk, 1.0)
    assert link.state is LinkState.READY


def test_boot_delay_validated() -> None:
    clk = Clock()
    with pytest.raises(ValueError):
        ArduinoLink(MockArduino(clock=clk), clock=clk, boot_delay_s=-1.0)
