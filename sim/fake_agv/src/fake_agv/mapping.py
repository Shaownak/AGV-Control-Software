"""Simulated SLAM: produce an occupancy-grid map of the simulated hall (walls of the room)."""

from __future__ import annotations

import math

from fleet_api.maps import MapDoc, encode_gray_png
from fleet_api.models import LiveMapMsg, Pose2D

from .sensors import Room

FREE = 254  # ROS map_server: p = (255 - v) / 255 -> ~0
OCCUPIED = 0  # p = 1
UNKNOWN = 205  # p ~ 0.2 as written by map_saver for unknown cells, but kept out of "free" below
DEFAULT_RESOLUTION_M = 0.05
WALL_THICKNESS_M = 0.10
MARGIN_M = 0.5
LIVE_RADIUS_M = 6.0  # the live map uncovers the hall this far around the driven path
LIVE_PNG_LEVEL = 1


def room_pixels(room: Room, resolution_m: float) -> tuple[float, float, int, int, bytes]:
    """(origin x, origin y, width, height, pixels) covering the room plus a margin: walls occupied, inside
    free, outside unknown."""
    x0, y0 = room.xmin - MARGIN_M, room.ymin - MARGIN_M
    width = math.ceil((room.xmax - room.xmin + 2 * MARGIN_M) / resolution_m)
    height = math.ceil((room.ymax - room.ymin + 2 * MARGIN_M) / resolution_m)
    pixels = bytearray(width * height)
    for row in range(height):
        y = y0 + (height - 1 - row + 0.5) * resolution_m
        for col in range(width):
            x = x0 + (col + 0.5) * resolution_m
            inside_outer = (room.xmin - WALL_THICKNESS_M <= x <= room.xmax + WALL_THICKNESS_M) and (
                room.ymin - WALL_THICKNESS_M <= y <= room.ymax + WALL_THICKNESS_M
            )
            inside_inner = (room.xmin + WALL_THICKNESS_M < x < room.xmax - WALL_THICKNESS_M) and (
                room.ymin + WALL_THICKNESS_M < y < room.ymax - WALL_THICKNESS_M
            )
            if inside_inner:
                value = FREE
            elif inside_outer:
                value = OCCUPIED
            else:
                value = UNKNOWN
            pixels[row * width + col] = value
    return x0, y0, width, height, bytes(pixels)


class LiveMap:
    """The map while mapping: unknown everywhere except within LIVE_RADIUS_M of where the AGV has been."""

    def __init__(self, room: Room, resolution_m: float = DEFAULT_RESOLUTION_M) -> None:
        self.resolution_m = resolution_m
        self.x0, self.y0, self.width, self.height, self._full = room_pixels(room, resolution_m)
        self._seen = bytearray([UNKNOWN]) * len(self._full)

    def reveal(self, x: float, y: float) -> None:
        r = LIVE_RADIUS_M / self.resolution_m
        col, row = (x - self.x0) / self.resolution_m, self.height - (y - self.y0) / self.resolution_m
        for i in range(max(0, math.ceil(row - r)), min(self.height, math.floor(row + r) + 1)):
            half = math.sqrt(max(0.0, r * r - (i - row) ** 2))
            a = i * self.width + max(0, round(col - half))
            b = i * self.width + min(self.width, round(col + half))
            if b > a:
                self._seen[a:b] = self._full[a:b]

    def message(self, agv_id: int, stamp: float) -> LiveMapMsg:
        return LiveMapMsg(
            agv_id=agv_id,
            stamp=stamp,
            resolution_m=self.resolution_m,
            origin=Pose2D(x=self.x0, y=self.y0),
            width=self.width,
            height=self.height,
            image_png=encode_gray_png(self.width, self.height, bytes(self._seen), LIVE_PNG_LEVEL),
        )


def generate_map(
    room: Room, map_id: str, version: int, name: str = "", resolution_m: float = DEFAULT_RESOLUTION_M
) -> MapDoc:
    x0, y0, width, height, pixels = room_pixels(room, resolution_m)
    return MapDoc(
        map_id=map_id,
        version=version,
        name=name or map_id,
        resolution_m=resolution_m,
        origin=Pose2D(x=x0, y=y0),
        width=width,
        height=height,
        image_png=encode_gray_png(width, height, pixels),
    ).with_checksum()
