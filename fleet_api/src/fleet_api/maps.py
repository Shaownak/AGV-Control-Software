"""Occupancy-grid map document (fleet API config kind `map`).

Follows the ROS map_server conventions (image + resolution + origin + thresholds) so the AGV can hand it
straight to Nav2/AMCL. The image is an 8-bit grayscale PNG: occupancy p = (255 - value) / 255,
free if p < free_thresh, occupied if p > occupied_thresh. Row 0 is the top of the image; the origin is the
map-frame pose of the lower-left pixel (origin.theta must be 0 in v1).
"""

from __future__ import annotations

import hashlib
import math
import struct
import zlib
from typing import Any, Literal, Self

from pydantic import Field, model_validator

from .checksum import canonical_json
from .formats import Identifier
from .models import FleetModel, Pose2D

MAP_FORMAT: Literal["fcs.map"] = "fcs.map"
MAP_FORMAT_VERSION: Literal[1] = 1
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
RESOLUTION_MIN_M = 0.005
RESOLUTION_MAX_M = 1.0
MAX_SIDE_PX = 8000
MAX_IMAGE_BYTES = 32 * 1024 * 1024
DEFAULT_OCCUPIED_THRESH = 0.65
DEFAULT_FREE_THRESH = 0.196  # ROS map_saver default: 205 (unknown) is not free
ORIGIN_THETA_TOLERANCE = 1e-9


class MapDoc(FleetModel):
    format: Literal["fcs.map"] = MAP_FORMAT
    format_version: Literal[1] = MAP_FORMAT_VERSION
    map_id: Identifier
    version: int = Field(ge=0)
    name: str = ""
    resolution_m: float = Field(ge=RESOLUTION_MIN_M, le=RESOLUTION_MAX_M)
    origin: Pose2D = Field(default_factory=Pose2D)
    width: int = Field(gt=0, le=MAX_SIDE_PX)
    height: int = Field(gt=0, le=MAX_SIDE_PX)
    occupied_thresh: float = Field(default=DEFAULT_OCCUPIED_THRESH, gt=0.0, lt=1.0)
    free_thresh: float = Field(default=DEFAULT_FREE_THRESH, gt=0.0, lt=1.0)
    image_png: bytes = Field(max_length=MAX_IMAGE_BYTES)
    checksum: str = ""

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.free_thresh >= self.occupied_thresh:
            raise ValueError("free_thresh must be below occupied_thresh")
        if not self.image_png.startswith(PNG_SIGNATURE):
            raise ValueError("image_png is not a PNG file")
        if abs(self.origin.theta) > ORIGIN_THETA_TOLERANCE:
            raise ValueError("rotated map origins are not supported (origin.theta must be 0)")
        return self

    # ------------------------------------------------------------ integrity

    def meta(self) -> dict[str, Any]:
        """Everything except the image bytes and the checksum (JSON-safe)."""
        return self.model_dump(mode="json", exclude={"image_png", "checksum"})

    def compute_checksum(self) -> str:
        body = dict(self.meta(), image_sha256=hashlib.sha256(self.image_png).hexdigest())
        return hashlib.sha256(canonical_json(body)).hexdigest()

    def with_checksum(self) -> MapDoc:
        return self.model_copy(update={"checksum": self.compute_checksum()})

    def checksum_ok(self) -> bool:
        return bool(self.checksum) and self.checksum == self.compute_checksum()

    def to_wire(self) -> dict[str, Any]:
        """Body for ConfigRequest/ConfigReply (MessagePack keeps the image as binary)."""
        return self.model_dump(mode="python")

    # ------------------------------------------------------------ geometry

    @property
    def size_m(self) -> tuple[float, float]:
        return self.width * self.resolution_m, self.height * self.resolution_m

    def bounds(self) -> tuple[float, float, float, float]:
        w, h = self.size_m
        return self.origin.x, self.origin.y, self.origin.x + w, self.origin.y + h

    def world_to_pixel(self, x: float, y: float) -> tuple[int, int] | None:
        """(column, row) of the pixel containing (x, y), row 0 at the top; None outside the map."""
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        col = math.floor((x - self.origin.x) / self.resolution_m)
        row_from_bottom = math.floor((y - self.origin.y) / self.resolution_m)
        if not (0 <= col < self.width and 0 <= row_from_bottom < self.height):
            return None
        return col, self.height - 1 - row_from_bottom

    def occupancy_of(self, value: int) -> float:
        """Occupancy probability of an 8-bit grayscale pixel value (ROS map_server, negate=0)."""
        return (255 - value) / 255.0


def encode_gray_png(width: int, height: int, pixels: bytes, level: int = 9) -> bytes:
    """Minimal 8-bit grayscale PNG encoder (stdlib only). `pixels` is row-major, row 0 at the top.
    `level`: zlib compression (1 = fast, 9 = small)."""
    if width <= 0 or height <= 0 or len(pixels) != width * height:
        raise ValueError("pixel buffer does not match width x height")

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    bit_depth, color_type_gray, no_interlace, filter_none = 8, 0, 0, b"\x00"
    ihdr = struct.pack(">IIBBBBB", width, height, bit_depth, color_type_gray, 0, 0, no_interlace)
    raw = b"".join(filter_none + pixels[r * width : (r + 1) * width] for r in range(height))
    idat = zlib.compress(raw, level)
    return PNG_SIGNATURE + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")
