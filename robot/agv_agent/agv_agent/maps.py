"""Map conversions on the AGV (no ROS): OccupancyGrid <-> fleet API MapDoc <-> map_server files.

- SLAM result: the agent keeps the latest `map` (nav_msgs/OccupancyGrid from slam_toolbox) and turns it into a
  MapDoc on STOP_MAPPING. Values: -1 unknown -> 205, 0..100 occupancy -> 254..0 (map_saver "trinary" style:
  free < 25 -> 254, occupied > 65 -> 0, else unknown 205). OccupancyGrid row 0 is the bottom; PNG row 0 the top.
- Localization: a MapDoc is written as <dir>/<map_id>_v<version>.png + .yaml for nav2 map_server.
"""

from __future__ import annotations

from array import array
from collections.abc import Sequence
from pathlib import Path

from fleet_api.maps import MapDoc, encode_gray_png
from fleet_api.models import LiveMapMsg, Pose2D

FREE_PX, UNKNOWN_PX, OCCUPIED_PX = 254, 205, 0
FREE_BELOW_PCT = 25  # map_saver defaults (free_thresh 0.25, occupied_thresh 0.65)
OCCUPIED_ABOVE_PCT = 65
LIVE_PNG_LEVEL = 1  # the live map is sent every few seconds: fast beats small


def _pixel(v: int) -> int:
    if v < 0:
        return UNKNOWN_PX
    if v < FREE_BELOW_PCT:
        return FREE_PX
    return OCCUPIED_PX if v > OCCUPIED_ABOVE_PCT else UNKNOWN_PX


# Indexed by the raw byte of an int8 cell, so a whole map converts in one bytes.translate().
_PIXEL_TABLE = bytes(_pixel(b - 256 if b > 127 else b) for b in range(256))


def occupancy_to_pixels(width: int, height: int, data: Sequence[int]) -> bytes:
    if len(data) != width * height:
        raise ValueError("occupancy data does not match width x height")

    px = array("b", data).tobytes().translate(_PIXEL_TABLE)
    # flip: grid row r (from the bottom) -> image row height-1-r
    return b"".join(px[row * width:(row + 1) * width] for row in range(height - 1, -1, -1))


def grid_to_live_map(agv_id: int, stamp: float, width: int, height: int, resolution_m: float,
                     origin_x: float, origin_y: float, data: Sequence[int]) -> LiveMapMsg:
    png = encode_gray_png(width, height, occupancy_to_pixels(width, height, data), LIVE_PNG_LEVEL)
    return LiveMapMsg(agv_id=agv_id, stamp=stamp, resolution_m=resolution_m, origin=Pose2D(x=origin_x, y=origin_y),
                      width=width, height=height, image_png=png)


def grid_to_mapdoc(map_id: str, version: int, name: str, width: int, height: int, resolution_m: float,
                   origin_x: float, origin_y: float, data: Sequence[int]) -> MapDoc:
    png = encode_gray_png(width, height, occupancy_to_pixels(width, height, data))
    return MapDoc(map_id=map_id, version=version, name=name, resolution_m=resolution_m,
                  origin=Pose2D(x=origin_x, y=origin_y, theta=0.0), width=width, height=height,
                  image_png=png).with_checksum()


def write_map_server_files(doc: MapDoc, folder: str | Path) -> Path:
    """Write the PNG + YAML that nav2 map_server loads; returns the YAML path."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{doc.map_id}_v{doc.version}"
    png = folder / f"{stem}.png"
    png.write_bytes(doc.image_png)
    yaml_path = folder / f"{stem}.yaml"
    yaml_path.write_text(
        f"image: {png.name}\n"
        f"mode: trinary\n"
        f"resolution: {doc.resolution_m}\n"
        f"origin: [{doc.origin.x}, {doc.origin.y}, 0.0]\n"
        f"negate: 0\n"
        f"occupied_thresh: {doc.occupied_thresh}\n"
        f"free_thresh: {doc.free_thresh}\n",
        encoding="utf-8",
    )
    return yaml_path
