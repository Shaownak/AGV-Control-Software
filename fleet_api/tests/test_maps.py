import struct
import zlib

import pytest
from pydantic import ValidationError

from fleet_api import decode, encode
from fleet_api.maps import PNG_SIGNATURE, MapDoc, encode_gray_png
from fleet_api.models import ConfigKind, ConfigOp, ConfigRequest, Pose2D

W, H = 40, 20


def make_map(**kw: object) -> MapDoc:
    pixels = bytes([254]) * (W * H)
    base: dict[str, object] = {
        "map_id": "hall_a",
        "version": 1,
        "resolution_m": 0.05,
        "origin": Pose2D(x=-1.0, y=-0.5),
        "width": W,
        "height": H,
        "image_png": encode_gray_png(W, H, pixels),
    }
    base.update(kw)
    return MapDoc.model_validate(base)


def decode_png_pixels(png: bytes) -> tuple[int, int, bytes]:
    """Tiny reader for the encoder's own output (filter 0 only)."""
    assert png.startswith(PNG_SIGNATURE)
    pos, idat, w, h = 8, b"", 0, 0
    while pos < len(png):
        (length,) = struct.unpack(">I", png[pos : pos + 4])
        kind, data = png[pos + 4 : pos + 8], png[pos + 8 : pos + 8 + length]
        (crc,) = struct.unpack(">I", png[pos + 8 + length : pos + 12 + length])
        assert crc == zlib.crc32(kind + data) & 0xFFFFFFFF
        if kind == b"IHDR":
            w, h = struct.unpack(">II", data[:8])
        elif kind == b"IDAT":
            idat += data
        pos += 12 + length
    raw = zlib.decompress(idat)
    rows = [raw[r * (w + 1) + 1 : (r + 1) * (w + 1)] for r in range(h)]
    return w, h, b"".join(rows)


def test_png_encoder_roundtrip() -> None:
    pixels = bytes((i * 7) % 256 for i in range(W * H))
    w, h, out = decode_png_pixels(encode_gray_png(W, H, pixels))
    assert (w, h, out) == (W, H, pixels)
    with pytest.raises(ValueError):
        encode_gray_png(W, H, b"\x00")


def test_checksum_covers_image_and_meta() -> None:
    m = make_map().with_checksum()
    assert m.checksum_ok()
    other_image = encode_gray_png(W, H, bytes([0]) * (W * H))
    assert not m.model_copy(update={"image_png": other_image}).checksum_ok()
    assert not m.model_copy(update={"resolution_m": 0.1}).checksum_ok()


def test_validation() -> None:
    with pytest.raises(ValidationError):
        make_map(image_png=b"GIF89a")
    with pytest.raises(ValidationError):
        make_map(free_thresh=0.7, occupied_thresh=0.6)
    with pytest.raises(ValidationError):
        make_map(origin=Pose2D(theta=0.5))
    with pytest.raises(ValidationError):
        make_map(resolution_m=0.0)


def test_geometry() -> None:
    m = make_map()  # 2.0 x 1.0 m, origin (-1, -0.5)
    assert m.bounds() == pytest.approx((-1.0, -0.5, 1.0, 0.5))
    assert m.world_to_pixel(-1.0, -0.5) == (0, H - 1)  # lower-left pixel
    assert m.world_to_pixel(0.99, 0.49) == (W - 1, 0)  # upper-right pixel
    assert m.world_to_pixel(1.0, 0.0) is None
    assert m.world_to_pixel(float("nan"), 0.0) is None
    assert m.occupancy_of(255) == 0.0 and m.occupancy_of(0) == 1.0


def test_travels_in_config_request() -> None:
    m = make_map().with_checksum()
    req = ConfigRequest(op=ConfigOp.PUT, kind=ConfigKind.MAP, doc_id=m.map_id, body=m.to_wire())
    out = decode(encode(req), ConfigRequest)
    assert isinstance(out.body, dict)
    back = MapDoc.model_validate(out.body)
    assert back == m and back.checksum_ok()
