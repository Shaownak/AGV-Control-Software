"""Pi side of the Pi <-> Arduino Mega serial protocol v1 (docs/serial_protocol.md).

Byte-for-byte the same as firmware/agv_mega/lib/fcs_protocol (C++). Golden frames in test_protocol.py are
also asserted by the firmware's native tests, so both implementations are checked against the same bytes.
Wire: COBS(msg_id | seq | len | payload | crc16_le) 0x00.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import ClassVar

PROTOCOL_VERSION = 1
MAX_PAYLOAD = 96
HEADER_SIZE = 3
CRC_SIZE = 2
MAX_PACKET = HEADER_SIZE + MAX_PAYLOAD + CRC_SIZE
SONAR_NO_ECHO = 0xFFFF
UNHOMED, HOMING, HOMED, HOMING_FAILED = 0, 1, 2, 3  # STATUS.homing_state
MAX_LOG_TEXT = MAX_PAYLOAD - 1


def cobs_max_encoded(n: int) -> int:
    return n + n // 254 + 1


MAX_FRAME = cobs_max_encoded(MAX_PACKET) + 1


# ------------------------------------------------------------------ COBS + CRC


def cobs_encode(data: bytes) -> bytes:
    out = bytearray([0])
    code_pos = 0
    code = 1
    for b in data:
        if b == 0:
            out[code_pos] = code
            code_pos = len(out)
            out.append(0)
            code = 1
        else:
            out.append(b)
            code += 1
            if code == 0xFF:
                out[code_pos] = code
                code_pos = len(out)
                out.append(0)
                code = 1
    out[code_pos] = code
    return bytes(out)


def cobs_decode(data: bytes) -> bytes:
    """Decode one COBS block (without delimiter). Raises ValueError on malformed input."""
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        code = data[i]
        i += 1
        if code == 0:
            raise ValueError("zero byte inside COBS block")
        end = i + code - 1
        if end > n or 0 in data[i:end]:
            raise ValueError("truncated or invalid COBS block")
        out += data[i:end]
        i = end
        if code != 0xFF and i < n:
            out.append(0)
    return bytes(out)


def crc16_ccitt(data: bytes, crc: int = 0xFFFF) -> int:
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


# ------------------------------------------------------------------ messages


class Message:
    ID: ClassVar[int]
    FMT: ClassVar[str]

    def values(self) -> tuple[int, ...]:
        raise NotImplementedError

    @classmethod
    def from_values(cls, v: tuple[int, ...]) -> Message:
        raise NotImplementedError

    def payload(self) -> bytes:
        return struct.pack(self.FMT, *self.values())

    @classmethod
    def parse(cls, payload: bytes) -> Message:
        if len(payload) != struct.calcsize(cls.FMT):
            raise ValueError(f"{cls.__name__}: payload {len(payload)} bytes, expected {struct.calcsize(cls.FMT)}")
        return cls.from_values(struct.unpack(cls.FMT, payload))


@dataclass
class Heartbeat(Message):
    ID: ClassVar[int] = 0x01
    FMT: ClassVar[str] = "<IBhhh"
    pi_time_ms: int = 0
    agv_state: int = 0
    vx_mm_s: int = 0
    vy_mm_s: int = 0
    wz_mrad_s: int = 0

    def values(self) -> tuple[int, ...]:
        return (self.pi_time_ms & 0xFFFFFFFF, self.agv_state, self.vx_mm_s, self.vy_mm_s, self.wz_mrad_s)

    @classmethod
    def from_values(cls, v: tuple[int, ...]) -> Heartbeat:
        return cls(*v)


@dataclass
class SteerTarget(Message):
    ID: ClassVar[int] = 0x02
    FMT: ClassVar[str] = "<hh"
    angle_cdeg: tuple[int, int] = (0, 0)

    def values(self) -> tuple[int, ...]:
        return tuple(self.angle_cdeg)

    @classmethod
    def from_values(cls, v: tuple[int, ...]) -> SteerTarget:
        return cls((v[0], v[1]))


@dataclass
class MotionEnable(Message):
    ID: ClassVar[int] = 0x03
    FMT: ClassVar[str] = "<B"
    enable: int = 0

    def values(self) -> tuple[int, ...]:
        return (self.enable,)

    @classmethod
    def from_values(cls, v: tuple[int, ...]) -> MotionEnable:
        if v[0] > 1:
            raise ValueError("MotionEnable.enable must be 0 or 1")
        return cls(v[0])


MAX_DUTY_PERMILLE = 1000


@dataclass
class WheelDuty(Message):
    """Test bot only (firmware env:testbot, docs/testbot.md): signed PWM duty per side, permille, 0 = left."""

    ID: ClassVar[int] = 0x0A
    FMT: ClassVar[str] = "<hh"
    duty_permille: tuple[int, int] = (0, 0)

    def values(self) -> tuple[int, ...]:
        return tuple(self.duty_permille)

    @classmethod
    def from_values(cls, v: tuple[int, ...]) -> WheelDuty:
        if any(abs(d) > MAX_DUTY_PERMILLE for d in v):
            raise ValueError("WheelDuty.duty_permille must be within +-1000")
        return cls((v[0], v[1]))


@dataclass
class LightState(Message):
    ID: ClassVar[int] = 0x04
    FMT: ClassVar[str] = "<BB"
    pattern: int = 0
    tower_bits: int = 0

    def values(self) -> tuple[int, ...]:
        return (self.pattern, self.tower_bits)

    @classmethod
    def from_values(cls, v: tuple[int, ...]) -> LightState:
        return cls(*v)


@dataclass
class ConfigSet(Message):
    ID: ClassVar[int] = 0x05
    FMT: ClassVar[str] = "<Bi"
    key: int = 0
    value: int = 0

    def values(self) -> tuple[int, ...]:
        return (self.key, self.value)

    @classmethod
    def from_values(cls, v: tuple[int, ...]) -> ConfigSet:
        return cls(*v)


@dataclass
class HomeRequest(Message):
    ID: ClassVar[int] = 0x06
    FMT: ClassVar[str] = "<B"
    module_mask: int = 0b11

    def values(self) -> tuple[int, ...]:
        return (self.module_mask,)

    @classmethod
    def from_values(cls, v: tuple[int, ...]) -> HomeRequest:
        return cls(v[0])


@dataclass
class FaultClear(Message):
    ID: ClassVar[int] = 0x07
    FMT: ClassVar[str] = "<I"
    fault_mask: int = 0xFFFFFFFF

    def values(self) -> tuple[int, ...]:
        return (self.fault_mask,)

    @classmethod
    def from_values(cls, v: tuple[int, ...]) -> FaultClear:
        return cls(v[0])


@dataclass
class Hello(Message):
    ID: ClassVar[int] = 0x08
    FMT: ClassVar[str] = "<B"
    protocol_version: int = PROTOCOL_VERSION

    def values(self) -> tuple[int, ...]:
        return (self.protocol_version,)

    @classmethod
    def from_values(cls, v: tuple[int, ...]) -> Hello:
        return cls(v[0])


@dataclass
class ConfigGet(Message):
    ID: ClassVar[int] = 0x09
    FMT: ClassVar[str] = "<B"
    key: int = 0

    def values(self) -> tuple[int, ...]:
        return (self.key,)

    @classmethod
    def from_values(cls, v: tuple[int, ...]) -> ConfigGet:
        return cls(v[0])


@dataclass
class Status(Message):
    ID: ClassVar[int] = 0x81
    FMT: ClassVar[str] = "<IhhBBBBBIH"
    mega_time_ms: int = 0
    steer_angle_cdeg: tuple[int, int] = (0, 0)
    homing_state: tuple[int, int] = (0, 0)
    bumpers: int = 0
    estop_inputs: int = 0
    contactor_closed: int = 0
    fault_bits: int = 0
    crc_errors: int = 0

    def values(self) -> tuple[int, ...]:
        return (self.mega_time_ms, *self.steer_angle_cdeg, *self.homing_state, self.bumpers, self.estop_inputs,
                self.contactor_closed, self.fault_bits, self.crc_errors)

    @classmethod
    def from_values(cls, v: tuple[int, ...]) -> Status:
        return cls(v[0], (v[1], v[2]), (v[3], v[4]), v[5], v[6], v[7], v[8], v[9])


@dataclass
class Imu(Message):
    ID: ClassVar[int] = 0x82
    FMT: ClassVar[str] = "<7h"
    accel_mg: tuple[int, int, int] = (0, 0, 0)
    gyro_cdeg_s: tuple[int, int, int] = (0, 0, 0)
    temp_cdeg_c: int = 0

    def values(self) -> tuple[int, ...]:
        return (*self.accel_mg, *self.gyro_cdeg_s, self.temp_cdeg_c)

    @classmethod
    def from_values(cls, v: tuple[int, ...]) -> Imu:
        return cls((v[0], v[1], v[2]), (v[3], v[4], v[5]), v[6])


@dataclass
class Battery(Message):
    ID: ClassVar[int] = 0x83
    FMT: ClassVar[str] = "<HiI"
    voltage_mv: int = 0
    current_ma: int = 0
    power_mw: int = 0

    def values(self) -> tuple[int, ...]:
        return (self.voltage_mv, self.current_ma, self.power_mw)

    @classmethod
    def from_values(cls, v: tuple[int, ...]) -> Battery:
        return cls(*v)


@dataclass
class Sonar(Message):
    ID: ClassVar[int] = 0x84
    FMT: ClassVar[str] = "<8H"
    range_mm: tuple[int, ...] = field(default_factory=lambda: (SONAR_NO_ECHO,) * 8)

    def values(self) -> tuple[int, ...]:
        return tuple(self.range_mm)

    @classmethod
    def from_values(cls, v: tuple[int, ...]) -> Sonar:
        return cls(tuple(v))


@dataclass
class HelloAck(Message):
    ID: ClassVar[int] = 0x85
    FMT: ClassVar[str] = "<BBBBH"
    protocol_version: int = PROTOCOL_VERSION
    fw_major: int = 0
    fw_minor: int = 0
    fw_patch: int = 0
    config_crc: int = 0

    def values(self) -> tuple[int, ...]:
        return (self.protocol_version, self.fw_major, self.fw_minor, self.fw_patch, self.config_crc)

    @classmethod
    def from_values(cls, v: tuple[int, ...]) -> HelloAck:
        return cls(*v)


@dataclass
class ConfigValue(Message):
    ID: ClassVar[int] = 0x86
    FMT: ClassVar[str] = "<BiB"
    key: int = 0
    value: int = 0
    status: int = 0

    def values(self) -> tuple[int, ...]:
        return (self.key, self.value, self.status)

    @classmethod
    def from_values(cls, v: tuple[int, ...]) -> ConfigValue:
        return cls(*v)


@dataclass
class Log(Message):
    ID: ClassVar[int] = 0x87
    FMT: ClassVar[str] = "<B"  # followed by up to 95 text bytes
    level: int = 1
    text: str = ""

    def payload(self) -> bytes:
        return bytes([self.level]) + self.text.encode("utf-8", "replace")[:MAX_LOG_TEXT]

    @classmethod
    def parse(cls, payload: bytes) -> Log:
        if not payload or len(payload) > MAX_PAYLOAD:
            raise ValueError("Log: bad payload length")
        return cls(payload[0], payload[1:].decode("utf-8", "replace"))


MESSAGES: dict[int, type[Message]] = {
    m.ID: m
    for m in (Heartbeat, SteerTarget, MotionEnable, LightState, ConfigSet, HomeRequest, FaultClear, Hello,
              ConfigGet, WheelDuty, Status, Imu, Battery, Sonar, HelloAck, ConfigValue, Log)
}


# ------------------------------------------------------------------ framing


@dataclass(frozen=True)
class Packet:
    msg_id: int
    seq: int
    payload: bytes

    def decode(self) -> Message:
        cls = MESSAGES.get(self.msg_id)
        if cls is None:
            raise ValueError(f"unknown message id 0x{self.msg_id:02x}")
        return cls.parse(self.payload)


def encode_frame(msg_id: int, seq: int, payload: bytes) -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("payload too long")
    raw = bytes([msg_id, seq & 0xFF, len(payload)]) + payload
    crc = crc16_ccitt(raw)
    return cobs_encode(raw + bytes([crc & 0xFF, crc >> 8])) + b"\x00"


def encode_message(msg: Message, seq: int) -> bytes:
    return encode_frame(msg.ID, seq, msg.payload())


@dataclass
class DecoderStats:
    frames_ok: int = 0
    crc_errors: int = 0
    format_errors: int = 0


class FrameDecoder:
    """Streaming decoder: feed bytes, get complete packets. Bad frames are counted and dropped."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self._overflow = False
        self.stats = DecoderStats()

    def feed(self, data: bytes) -> list[Packet]:
        out: list[Packet] = []
        for b in data:
            if b != 0:
                if len(self._buf) < MAX_FRAME:
                    self._buf.append(b)
                else:
                    self._overflow = True
                continue
            block, overflow = bytes(self._buf), self._overflow
            self._buf.clear()
            self._overflow = False
            if not block:
                continue
            if overflow:
                self.stats.format_errors += 1
                continue
            try:
                raw = cobs_decode(block)
            except ValueError:
                self.stats.format_errors += 1
                continue
            if len(raw) < HEADER_SIZE + CRC_SIZE or raw[2] != len(raw) - HEADER_SIZE - CRC_SIZE:
                self.stats.format_errors += 1
                continue
            if crc16_ccitt(raw[:-2]) != raw[-2] | (raw[-1] << 8):
                self.stats.crc_errors += 1
                continue
            self.stats.frames_ok += 1
            out.append(Packet(raw[0], raw[1], raw[HEADER_SIZE:-CRC_SIZE]))
        return out
