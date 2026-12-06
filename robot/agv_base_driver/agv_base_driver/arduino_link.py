"""Pi side of the Mega serial link (docs/serial_protocol.md section 7).

`ArduinoLink.poll(now_s)` is called from the driver loop. It reads and decodes frames, runs the start-up
sequence (HELLO -> CONFIG -> READY) and sends the heartbeat at 20 Hz. Safety stays on the Mega: if this
code stops, the Mega's 200 ms heartbeat watchdog opens the contactor.
"""

from __future__ import annotations

import enum
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

from . import mega_config
from .protocol import (
    PROTOCOL_VERSION,
    Battery,
    ConfigSet,
    ConfigValue,
    FaultClear,
    FrameDecoder,
    Heartbeat,
    Hello,
    HelloAck,
    HomeRequest,
    Imu,
    LightState,
    Log,
    Message,
    MotionEnable,
    Sonar,
    Status,
    SteerTarget,
    WheelDuty,
    encode_message,
)

HELLO_PERIOD_S = 0.2
HEARTBEAT_PERIOD_S = 0.05
CONFIG_REPLY_TIMEOUT_S = 0.5
STEER_RESEND_PERIOD_S = 0.1
DUTY_RESEND_PERIOD_S = 0.05  # test bot: the Mega zeroes the PWM after 200 ms without WHEEL_DUTY
STATUS_TIMEOUT_S = 0.5  # no STATUS for this long -> link lost, restart with HELLO
MAX_LOG_LINES = 100


class Transport(Protocol):
    def write(self, data: bytes) -> None: ...
    def read(self) -> bytes: ...  # non-blocking: whatever is available, possibly b""
    def close(self) -> None: ...


class SerialTransport:
    """pyserial transport. Port defaults to the udev symlink from deploy/pi (TODO(hardware): confirm)."""

    def __init__(self, port: str = "/dev/agv_mega", baud: int = 1_000_000) -> None:
        import serial  # imported here so the rest of the package works without pyserial

        self._ser = serial.Serial(port, baud, timeout=0, write_timeout=0.05)

    def write(self, data: bytes) -> None:
        self._ser.write(data)

    def read(self) -> bytes:
        n = self._ser.in_waiting
        return bytes(self._ser.read(n)) if n else b""

    def close(self) -> None:
        self._ser.close()


class LinkState(enum.Enum):
    HELLO = "hello"
    CONFIG = "config"
    READY = "ready"
    FAULT = "fault"  # protocol mismatch or rejected config: no motion until fixed


@dataclass
class LinkStats:
    tx_frames: int = 0
    rx_frames: int = 0
    resyncs: int = 0


class ArduinoLink:
    def __init__(self, transport: Transport, config: Mapping[int, int] | None = None,
                 clock: Callable[[], float] = time.monotonic, auto_home: bool = True,
                 boot_delay_s: float = 0.0) -> None:
        """`boot_delay_s`: silence after opening the port and after every link restart before the first HELLO.
        Opening the USB port resets a real Mega, and its bootloader (stk500v2) keeps waiting for as long as bytes
        keep arriving, so HELLOs sent right away hold it in the bootloader for ever. 0 for mocks."""
        if not 0.0 <= boot_delay_s <= 10.0:
            raise ValueError("boot_delay_s must be in [0, 10]")
        self.boot_delay_s = boot_delay_s
        self._t = transport
        self._clock = clock
        self.config = dict(config) if config is not None else mega_config.resolve({})
        self.expected_crc = mega_config.config_crc(self.config)
        self.auto_home = auto_home
        self.decoder = FrameDecoder()
        self.stats = LinkStats()
        self.state = LinkState.HELLO
        self.fault_reason = ""
        self.hello_ack: HelloAck | None = None
        self.status: Status | None = None
        self.imu: Imu | None = None
        self.battery: Battery | None = None
        self.sonar: Sonar | None = None
        self.logs: deque[Log] = deque(maxlen=MAX_LOG_LINES)  # recent history
        self._new_logs: list[Log] = []
        self.status_stamp_s = -1.0
        self._seq = 0
        self._t0 = clock()
        self._next_hello = clock() + boot_delay_s
        self._next_hb = 0.0
        self._pending: dict[int, float] = {}  # config key -> time sent
        self._cmd = Heartbeat()
        self._steer: tuple[int, int] | None = None
        self._steer_sent_at = -1.0
        self._enable_req = False
        self._duty: tuple[int, int] | None = None  # test bot only (WHEEL_DUTY); None = never sent (AGV)
        self._duty_sent_at = -1.0

    # ---- commands from the driver -------------------------------------------------------------
    def set_motion(self, agv_state: int, vx_m_s: float, vy_m_s: float, wz_rad_s: float) -> None:
        """Commanded body velocity reported in the heartbeat (the Mega uses it for the sonar stop rule)."""
        def mm(v: float) -> int:
            return max(-32768, min(32767, round(v * 1000.0)))
        self._cmd = Heartbeat(0, agv_state & 0xFF, mm(vx_m_s), mm(vy_m_s), mm(wz_rad_s))

    def set_steer(self, angles_cdeg: tuple[int, int]) -> None:
        if angles_cdeg != self._steer:
            self._steer = angles_cdeg
            self._steer_sent_at = -1.0

    def set_wheel_duty(self, duty_permille: tuple[int, int]) -> None:
        """Test bot: PWM duty per side (firmware env:testbot). Sent on change and every 50 ms while READY."""
        if duty_permille != self._duty:
            self._duty = duty_permille
            self._duty_sent_at = -1.0

    def request_enable(self, enable: bool) -> None:
        """Ask for the contactor, sent on change; the Mega decides (homed, no faults). If the Mega opens the
        contactor by itself the request is dropped, so motion resumes only after a new explicit request."""
        if enable == self._enable_req:
            return
        self._enable_req = enable
        if self.state is LinkState.READY or not enable:
            self._send(MotionEnable(1 if enable else 0))

    @property
    def enable_requested(self) -> bool:
        return self._enable_req

    def home(self, module_mask: int = 0b11) -> None:
        self._send(HomeRequest(module_mask & 0b11))

    def clear_faults(self, mask: int = 0xFFFFFFFF) -> None:
        self._send(FaultClear(mask))

    def set_lights(self, pattern: int, tower_bits: int = 0) -> None:
        self._send(LightState(pattern, tower_bits))

    # ---- state ------------------------------------------------------------------------------------
    @property
    def ready(self) -> bool:
        return self.state is LinkState.READY

    def status_fresh(self, now_s: float) -> bool:
        return self.status_stamp_s >= 0 and now_s - self.status_stamp_s <= STATUS_TIMEOUT_S

    # ---- loop -------------------------------------------------------------------------------------
    def poll(self, now_s: float | None = None) -> None:
        now = self._clock() if now_s is None else now_s
        for pkt in self.decoder.feed(self._t.read()):
            self.stats.rx_frames += 1
            try:
                self._handle(pkt.decode(), now)
            except (KeyError, ValueError) as exc:
                self._log(Log(3, f"bad packet 0x{pkt.msg_id:02x}: {exc}"))
        if self.state is LinkState.HELLO:
            if now >= self._next_hello:
                self._send(Hello(PROTOCOL_VERSION))
                self._next_hello = now + HELLO_PERIOD_S
            return
        if self.state is LinkState.FAULT:
            return
        if self.status_stamp_s >= 0 and not self.status_fresh(now):
            self._restart("status timeout")
            return
        if self.state is LinkState.CONFIG:
            stale = [k for k, t in self._pending.items() if now - t > CONFIG_REPLY_TIMEOUT_S]
            for key in stale:
                self._send(ConfigSet(key, self.config[key]))
                self._pending[key] = now
        if self.state is LinkState.READY:
            if now >= self._next_hb:
                ms = int((now - self._t0) * 1000.0) & 0xFFFFFFFF
                c = self._cmd
                self._send(Heartbeat(ms, c.agv_state, c.vx_mm_s, c.vy_mm_s, c.wz_mrad_s))
                self._next_hb = now + HEARTBEAT_PERIOD_S
            resend_due = self._steer_sent_at < 0 or now - self._steer_sent_at >= STEER_RESEND_PERIOD_S
            if self._steer is not None and resend_due:
                self._send(SteerTarget(self._steer))
                self._steer_sent_at = now
            duty_due = self._duty_sent_at < 0 or now - self._duty_sent_at >= DUTY_RESEND_PERIOD_S
            if self._duty is not None and duty_due:
                self._send(WheelDuty(self._duty))
                self._duty_sent_at = now

    def _handle(self, msg: Message, now: float) -> None:
        if isinstance(msg, Status):
            if self.status is not None and msg.mega_time_ms + 1000 < self.status.mega_time_ms:
                self.status = msg
                self._restart("Mega reset detected")
                return
            prev = self.status
            if self._enable_req and prev is not None and prev.contactor_closed and not msg.contactor_closed:
                self._enable_req = False
                self._log(Log(2, f"contactor opened by the Mega (faults 0x{msg.fault_bits:08x})"))
            self.status, self.status_stamp_s = msg, now
        elif isinstance(msg, Imu):
            self.imu = msg
        elif isinstance(msg, Battery):
            self.battery = msg
        elif isinstance(msg, Sonar):
            self.sonar = msg
        elif isinstance(msg, Log):
            self._log(msg)
        elif isinstance(msg, HelloAck) and self.state is LinkState.HELLO:
            self.hello_ack = msg
            if msg.protocol_version != PROTOCOL_VERSION:
                self._fault(f"protocol version {msg.protocol_version} != {PROTOCOL_VERSION}")
                return
            self.state = LinkState.CONFIG
            self._pending = {}
            for key, value in self.config.items():
                self._send(ConfigSet(key, value))
                self._pending[key] = now
        elif isinstance(msg, ConfigValue) and self.state is LinkState.CONFIG and msg.key in self._pending:
            if msg.status != mega_config.STATUS_OK:
                self._fault(f"Mega rejected config key {msg.key} (status {msg.status})")
                return
            del self._pending[msg.key]
            if not self._pending:
                self.state = LinkState.READY
                self._next_hb = now
                self._steer_sent_at = -1.0
                if self.auto_home:
                    self.home(0b11)

    def _log(self, entry: Log) -> None:
        self.logs.append(entry)
        if len(self._new_logs) < MAX_LOG_LINES:
            self._new_logs.append(entry)

    def drain_logs(self) -> list[Log]:
        """Log lines (from the Mega and from the link itself) since the last call."""
        out, self._new_logs = self._new_logs, []
        return out

    def _restart(self, reason: str) -> None:
        self.stats.resyncs += 1
        self._log(Log(2, f"link restart: {reason}"))
        self.state = LinkState.HELLO
        self.status_stamp_s = -1.0
        self._next_hello = self._clock() + self.boot_delay_s  # the Mega may have just reset into its bootloader
        self._enable_req = False

    def _fault(self, reason: str) -> None:
        self.state = LinkState.FAULT
        self.fault_reason = reason
        self._log(Log(4, reason))

    def _send(self, msg: Message) -> None:
        self._t.write(encode_message(msg, self._seq))
        self._seq = (self._seq + 1) & 0xFF
        self.stats.tx_frames += 1
