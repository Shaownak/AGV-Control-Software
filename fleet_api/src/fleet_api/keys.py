"""Zenoh key expressions of the fleet API (docs/fleet_api.md §2)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

PREFIX = "fcs"
AGV_ID_MIN = 1
AGV_ID_MAX = 999
AGV_SEGMENT_MIN_DIGITS = 2

STOP_ALL = f"{PREFIX}/fleet/stop_all"
PC_HEARTBEAT = f"{PREFIX}/pc/heartbeat"

_SEGMENT_RE = re.compile(r"^[0-9]{2,3}$")
_CAMERA_RE = re.compile(r"^[a-z0-9_]{1,32}$")


class Topic(StrEnum):
    """Per-AGV key suffixes. Publications unless noted."""

    INFO = "info"
    STATUS = "status"
    PATH = "path"
    SCAN = "scan"
    LIVE_MAP = "live_map"  # SLAM map while mapping
    SONAR = "sonar"
    HEALTH = "health"
    ALARM = "alarm"
    EVENT = "event"
    DETECTIONS = "detections"  # followed by /<camera>
    LOG = "log"
    TELEOP = "teleop"  # PC -> AGV
    ALIVE = "alive"  # liveliness token
    CMD = "cmd"  # queryable
    CONFIG = "config"  # queryable
    LOGS = "logs"  # queryable
    JOURNAL = "journal"  # queryable (log upload and sync)
    VIDEO = "video"  # queryable


def validate_agv_id(agv_id: int) -> int:
    if isinstance(agv_id, bool) or not isinstance(agv_id, int):
        raise TypeError(f"agv_id must be int, got {type(agv_id).__name__}")
    if not AGV_ID_MIN <= agv_id <= AGV_ID_MAX:
        raise ValueError(f"agv_id {agv_id} outside {AGV_ID_MIN}..{AGV_ID_MAX}")
    return agv_id


def agv_segment(agv_id: int) -> str:
    """Key segment for an AGV id: zero-padded to at least 2 digits (7 -> '07')."""
    return f"{validate_agv_id(agv_id):0{AGV_SEGMENT_MIN_DIGITS}d}"


def parse_agv_segment(segment: str) -> int:
    if not _SEGMENT_RE.match(segment):
        raise ValueError(f"invalid AGV key segment {segment!r}")
    agv_id = int(segment)
    if agv_segment(agv_id) != segment:
        raise ValueError(f"non-canonical AGV key segment {segment!r}")
    return agv_id


def ros_namespace(agv_id: int) -> str:
    return f"/agv_{agv_segment(agv_id)}"


def agv_key(agv_id: int, topic: Topic, camera: str | None = None) -> str:
    base = f"{PREFIX}/agv/{agv_segment(agv_id)}/{topic.value}"
    if topic is Topic.DETECTIONS:
        if camera is None or not _CAMERA_RE.match(camera):
            raise ValueError(f"detections key needs a valid camera name, got {camera!r}")
        return f"{base}/{camera}"
    if camera is not None:
        raise ValueError(f"camera is only valid for {Topic.DETECTIONS.value}")
    return base


def agv_wildcard(topic: Topic) -> str:
    """Key expression matching `topic` for every AGV (detections: every camera)."""
    suffix = f"{topic.value}/*" if topic is Topic.DETECTIONS else topic.value
    return f"{PREFIX}/agv/*/{suffix}"


def agv_all(agv_id: int) -> str:
    """Key expression matching everything published under one AGV."""
    return f"{PREFIX}/agv/{agv_segment(agv_id)}/**"


@dataclass(frozen=True)
class ParsedKey:
    agv_id: int
    topic: Topic
    camera: str | None = None


def parse_agv_key(key: str) -> ParsedKey:
    parts = key.split("/")
    if len(parts) < 4 or parts[0] != PREFIX or parts[1] != "agv":
        raise ValueError(f"not an AGV key: {key!r}")
    agv_id = parse_agv_segment(parts[2])
    try:
        topic = Topic(parts[3])
    except ValueError as exc:
        raise ValueError(f"unknown topic in key {key!r}") from exc
    if topic is Topic.DETECTIONS:
        if len(parts) != 5 or not _CAMERA_RE.match(parts[4]):
            raise ValueError(f"bad detections key {key!r}")
        return ParsedKey(agv_id, topic, parts[4])
    if len(parts) != 4:
        raise ValueError(f"unexpected key depth {key!r}")
    return ParsedKey(agv_id, topic)
