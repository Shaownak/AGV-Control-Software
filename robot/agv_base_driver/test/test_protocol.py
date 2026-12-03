import pytest

from agv_base_driver.protocol import (
    MAX_FRAME,
    MESSAGES,
    Battery,
    ConfigValue,
    FrameDecoder,
    Heartbeat,
    Hello,
    Imu,
    Log,
    MotionEnable,
    Sonar,
    Status,
    SteerTarget,
    WheelDuty,
    cobs_decode,
    cobs_encode,
    crc16_ccitt,
    encode_frame,
    encode_message,
)

# Golden frames: the firmware's native test (firmware/agv_mega/test/test_protocol) asserts the same bytes.
GOLDEN_HEARTBEAT = bytes.fromhex("0c01070b04030201030cfefa0518fc381700")
GOLDEN_STATUS = bytes.fromhex("0781c81340e2010cd2041fef02030a010134120105e8fdbbc500")
GOLDEN_HELLO = bytes.fromhex("0208050101132200")
GOLDEN_WHEEL_DUTY = bytes.fromhex("0a0a090418fc19029a5200")  # test bot only


def test_crc_check_value() -> None:
    assert crc16_ccitt(b"123456789") == 0x29B1


@pytest.mark.parametrize(
    ("raw", "enc"),
    [
        (b"\x00", b"\x01\x01"),
        (b"\x00\x00", b"\x01\x01\x01"),
        (b"\x11\x22\x00\x33", b"\x03\x11\x22\x02\x33"),
        (b"\x11\x22\x33\x44", b"\x05\x11\x22\x33\x44"),
    ],
)
def test_cobs_vectors(raw: bytes, enc: bytes) -> None:
    assert cobs_encode(raw) == enc
    assert cobs_decode(enc) == raw


def test_cobs_long_runs() -> None:
    for n in (253, 254, 255, 300):
        data = bytes(1 + i % 255 for i in range(n))
        enc = cobs_encode(data)
        assert 0 not in enc and cobs_decode(enc) == data


def test_golden_frames_match_firmware() -> None:
    hb = Heartbeat(pi_time_ms=0x01020304, agv_state=3, vx_mm_s=-500, vy_mm_s=250, wz_mrad_s=-1000)
    assert encode_message(hb, 7) == GOLDEN_HEARTBEAT
    st = Status(123456, (1234, -4321), (2, 3), 0x0A, 1, 1, 0x1234, 65000)
    assert encode_message(st, 200) == GOLDEN_STATUS
    assert encode_message(Hello(), 0) == GOLDEN_HELLO
    assert encode_message(WheelDuty((-1000, 537)), 9) == GOLDEN_WHEEL_DUTY


def test_roundtrip_every_message() -> None:
    samples = [
        Heartbeat(1, 2, 3, 4, 5),
        SteerTarget((-9000, 4500)),
        MotionEnable(1),
        WheelDuty((-1000, 537)),
        Status(1, (2, 3), (2, 2), 1, 0, 1, 0x80000001, 7),
        Imu((1, 2, 3), (4, 5, 6), 3550),
        Battery(15800, -8000, 126400),
        Sonar((100, 200, 300, 400, 500, 600, 700, 0xFFFF)),
        ConfigValue(2, -9000, 3),
        Log(3, "homing failed: module 1"),
    ]
    dec = FrameDecoder()
    stream = b"".join(encode_message(m, i) for i, m in enumerate(samples))
    packets = dec.feed(stream)
    assert [p.decode() for p in packets] == samples
    assert [p.seq for p in packets] == list(range(len(samples)))
    assert set(MESSAGES) >= {m.ID for m in samples}


def test_decoder_handles_garbage_crc_errors_and_split_reads() -> None:
    dec = FrameDecoder()
    assert dec.feed(b"\x13\x37\x42\x00") == []
    bad = bytearray(GOLDEN_HELLO)
    bad[-2] ^= 0x10  # corrupt a CRC byte (byte 2 is a COBS code byte -> format error)
    assert dec.feed(bytes(bad)) == []
    assert dec.stats.crc_errors == 1
    # A frame split over several reads still decodes.
    assert dec.feed(GOLDEN_HEARTBEAT[:5]) == []
    out = dec.feed(GOLDEN_HEARTBEAT[5:])
    assert len(out) == 1 and isinstance(out[0].decode(), Heartbeat)


def test_decoder_overflow_and_length_checks() -> None:
    dec = FrameDecoder()
    assert dec.feed(b"\x55" * 300 + b"\x00") == []
    assert dec.stats.format_errors == 1
    assert len(dec.feed(GOLDEN_HELLO)) == 1
    with pytest.raises(ValueError):
        encode_frame(0x87, 0, b"x" * 97)
    with pytest.raises(ValueError):
        Heartbeat.parse(b"\x00" * 10)
    with pytest.raises(ValueError):
        MotionEnable.parse(b"\x02")
    assert len(GOLDEN_STATUS) <= MAX_FRAME


def test_wheel_duty_range_checked() -> None:
    with pytest.raises(ValueError):
        WheelDuty.from_values((1001, 0))
    assert WheelDuty.from_values((1000, -1000)).duty_permille == (1000, -1000)
