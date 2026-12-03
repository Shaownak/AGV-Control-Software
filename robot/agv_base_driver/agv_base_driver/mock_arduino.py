"""Simulated Mega behind the `Transport` interface, for tests and `use_mock_hardware:=true`.

It models the parts the Pi depends on: HELLO/config handshake, homing, steering that follows the target at
the configured rate, the contactor rules (homed, enable after the last fault, 200 ms heartbeat watchdog,
E-stop/bumper inputs) and periodic STATUS/IMU/BATTERY/SONAR. The real rules are unit-tested in the firmware
(lib/fcs_logic); this mock is deliberately simpler.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable

from . import mega_config
from .protocol import (
    HOMED,
    HOMING,
    PROTOCOL_VERSION,
    SONAR_NO_ECHO,
    UNHOMED,
    Battery,
    ConfigGet,
    ConfigSet,
    ConfigValue,
    FaultClear,
    FrameDecoder,
    Heartbeat,
    Hello,
    HelloAck,
    HomeRequest,
    Imu,
    Message,
    MotionEnable,
    Sonar,
    Status,
    SteerTarget,
    WheelDuty,
    encode_message,
)
from .sim_battery import SimBattery

F_ESTOP_A, F_ESTOP_B, F_BUMPER, F_SONAR, F_HB_LOST, F_HOMING = 1, 2, 4, 8, 16, 32
F_CONFIG_INVALID = 1 << 11
LATCHING = F_ESTOP_A | F_ESTOP_B | F_BUMPER | F_SONAR | F_HB_LOST | F_HOMING
HEARTBEAT_TIMEOUT_S = 0.2
STATUS_PERIOD_S = 0.02
BATTERY_PERIOD_S = 0.1
SONAR_PERIOD_S = 0.25
MOCK_HOMING_TIME_S = 1.0


class MockArduino:
    def __init__(self, clock: Callable[[], float] = time.monotonic, protocol_version: int = PROTOCOL_VERSION,
                 battery_mv: int = 15800) -> None:
        self._clock = clock
        self.protocol_version = protocol_version
        self.decoder = FrameDecoder()
        self._out = bytearray()
        self._seq = 0
        self._t0 = clock()
        self._last = self._t0
        self.config = {e.key: e.default for e in mega_config.ENTRIES}
        self._received: set[int] = set()
        self.angle_cdeg = [0.0, 0.0]
        self.wheel_duty: tuple[int, int] = (0, 0)
        self.wheel_duty_frames = 0
        self.target_cdeg = [0.0, 0.0]
        self.homing = [UNHOMED, UNHOMED]
        self._homing_until = -1.0
        self.contactor = False
        self.faults = 0
        self.estop = 0
        self.bumpers = 0
        self.sonar_mm = [SONAR_NO_ECHO] * 8
        self.battery_mv = battery_mv
        self.battery: SimBattery | None = None  # set in simulation: voltage / current from the battery model
        self.speed_m_s = 0.0  # body speed (set by the node from odometry) for the battery model
        self.last_heartbeat: Heartbeat | None = None
        self._hb_at = -1.0
        self._next_status = self._next_batt = self._next_sonar = self._t0
        self.connected = True  # False simulates an unplugged cable
        self.gyro_z_cdeg_s = 0  # set by the node in mock mode from odometry, so the EKF sees rotation
        self.received: list[Message] = []

    # ---- Transport ----------------------------------------------------------------------------------
    def write(self, data: bytes) -> None:
        if not self.connected:
            return
        for pkt in self.decoder.feed(data):
            msg = pkt.decode()
            self.received.append(msg)
            self._handle(msg)

    def read(self) -> bytes:
        self._step()
        if not self.connected:
            self._out.clear()
            return b""
        out, self._out = bytes(self._out), bytearray()
        return out

    def close(self) -> None:
        self.connected = False

    # ---- test hooks ----------------------------------------------------------------------------------
    def press_estop(self, pressed: bool = True) -> None:
        self.estop = 0b01 if pressed else 0

    def press_bumper(self, mask: int) -> None:
        self.bumpers = mask

    def reset(self) -> None:
        """Simulate a Mega reboot: everything back to power-up state."""
        self.__init__(self._clock, self.protocol_version, self.battery_mv)  # type: ignore[misc]

    @property
    def config_valid(self) -> bool:
        required = {e.key for e in mega_config.ENTRIES if e.required}
        return required <= self._received

    # ---- internals ---------------------------------------------------------------------------------
    def _send(self, msg: Message) -> None:
        self._out += encode_message(msg, self._seq)
        self._seq = (self._seq + 1) & 0xFF

    def _handle(self, msg: Message) -> None:
        now = self._clock()
        if isinstance(msg, Hello):
            self._send(HelloAck(self.protocol_version, 0, 1, 0, mega_config.config_crc(self.config)))
        elif isinstance(msg, ConfigSet):
            entry = mega_config.BY_KEY.get(msg.key)
            if entry is None:
                status = mega_config.STATUS_UNKNOWN_KEY
            elif not entry.min <= msg.value <= entry.max:
                status = mega_config.STATUS_OUT_OF_RANGE
            elif entry.locked_when_enabled and self.contactor:
                status = mega_config.STATUS_LOCKED
            else:
                status = mega_config.STATUS_OK
                self.config[msg.key] = msg.value
                self._received.add(msg.key)
            self._send(ConfigValue(msg.key, self.config.get(msg.key, 0), status))
        elif isinstance(msg, ConfigGet):
            known = msg.key in self.config
            self._send(ConfigValue(msg.key, self.config.get(msg.key, 0), 0 if known else 1))
        elif isinstance(msg, Heartbeat):
            self.last_heartbeat = msg
            self._hb_at = now
        elif isinstance(msg, SteerTarget):
            lo, hi = self.config[2], self.config[3]
            self.target_cdeg = [float(max(lo, min(hi, a))) for a in msg.angle_cdeg]
        elif isinstance(msg, HomeRequest):
            if self.estop or not self.config_valid:
                return
            self.contactor = False
            for i in range(2):
                if msg.module_mask & (1 << i):
                    self.homing[i] = HOMING
            self._homing_until = now + MOCK_HOMING_TIME_S
        elif isinstance(msg, MotionEnable):
            if not msg.enable:
                self.contactor = False
            elif self._stop_active(now) == 0 and self.faults & LATCHING == 0 and self.homing == [HOMED, HOMED]:
                self.contactor = True
        elif isinstance(msg, WheelDuty):  # test bot frames: recorded for tests, no motion model
            self.wheel_duty = msg.duty_permille
            self.wheel_duty_frames += 1
        elif isinstance(msg, FaultClear):
            self.faults &= ~(msg.fault_mask & LATCHING & ~self._stop_active(now))

    def _stop_active(self, now: float) -> int:
        f = 0
        if self.estop & 1:
            f |= F_ESTOP_A
        if self.estop & 2:
            f |= F_ESTOP_B
        if self.bumpers:
            f |= F_BUMPER
        if self._hb_at >= 0 and now - self._hb_at > HEARTBEAT_TIMEOUT_S:
            f |= F_HB_LOST
        return f

    def _drive_steering(self, dt: float, enabled: bool) -> None:
        """Steppers: move toward the target at steer_max_rate (key 4) while enabled, else hold."""
        if not enabled:
            return
        max_step = self.config[4] * dt
        for i in range(2):
            err = self.target_cdeg[i] - self.angle_cdeg[i]
            self.angle_cdeg[i] += math.copysign(min(abs(err), max_step), err)

    def _step(self) -> None:
        now = self._clock()
        dt = max(0.0, now - self._last)
        self._last = now
        stop = self._stop_active(now)
        if stop:
            self.faults |= stop
            self.contactor = False
        if self.homing.count(HOMING) and now >= self._homing_until:
            self.homing = [HOMED if h == HOMING else h for h in self.homing]
            self.angle_cdeg = [0.0, 0.0]
            self.target_cdeg = [0.0, 0.0]
            self.faults &= ~F_HOMING
        if not self.config_valid:
            self.faults |= F_CONFIG_INVALID
        else:
            self.faults &= ~F_CONFIG_INVALID
        hb_ok = self._hb_at >= 0 and not stop & F_HB_LOST
        self._drive_steering(dt, hb_ok and self.homing == [HOMED, HOMED] and not self.estop)
        # After a long pause (debugger, test time jump) skip the backlog instead of flooding the link.
        self._next_status = max(self._next_status, now - 0.1)
        self._next_batt = max(self._next_batt, now - 0.1)
        self._next_sonar = max(self._next_sonar, now - 0.25)
        while now >= self._next_status:
            self._next_status += STATUS_PERIOD_S
            ms = int((now - self._t0) * 1000) & 0xFFFFFFFF
            self._send(Status(ms, (round(self.angle_cdeg[0]), round(self.angle_cdeg[1])), tuple(self.homing),  # type: ignore[arg-type]
                              self.bumpers, self.estop, int(self.contactor), self.faults, 0))
            self._send(Imu((0, 0, 1000), (0, 0, int(self.gyro_z_cdeg_s)), 2500))
        if self.battery is not None:
            self.battery.step(dt, self.speed_m_s)
            self.battery_mv = self.battery.voltage_mv
        while now >= self._next_batt:
            self._next_batt += BATTERY_PERIOD_S
            ma = self.battery.current_ma if self.battery is not None else -2000
            self._send(Battery(self.battery_mv, ma, abs(self.battery_mv * ma) // 1000))
        while now >= self._next_sonar:
            self._next_sonar += SONAR_PERIOD_S
            self._send(Sonar(tuple(self.sonar_mm)))
