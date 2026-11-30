"""Detection rules on the AGV (P3.5, docs/traffic_protocol.md §7): camera detections -> slow / stop / alarm.

Each detection gets a bearing in the base frame from its camera's mounting and field of view, and a range: from
the LiDAR returns inside the box's bearing window when there are any (fusion), else from the box height with the
pinhole model and an assumed object height. A rule matches when the class, score, zone (ahead / behind / left /
right / any, from the bearing) and range fit; its effect lasts `hold_s` after the last match.

Effects only add restrictions: `slow` lowers the speed limit (the lowest active one wins), `stop` holds the AGV
(route following waits, a free goal is cancelled and re-sent once clear, teleop is zeroed) and `alarm` raises
DETECTION-ALARM. Detections older than `max_age_s` are ignored, so a silent camera never keeps a rule active.

TODO(hardware): camera field of view and mounting from the real C260 cameras; object heights per class.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

from fleet_api.formats import DetectionAction, DetectionRule, DetectionZone
from fleet_api.models import Detection, DetectionsMsg

ZONE_HALF_ANGLE_RAD = math.pi / 4  # ahead = +-45 deg around the base x axis; left / right / behind likewise


@dataclass(frozen=True)
class CameraGeometry:
    yaw_rad: float = 0.0  # optical axis in the base frame (front 0, rear pi)
    hfov_rad: float = math.radians(60.0)  # TODO(hardware): C260 horizontal field of view
    x_m: float = 0.30  # camera position along the base x axis (range is measured from the base centre)


@dataclass(frozen=True)
class PerceptionParams:
    max_age_s: float = 1.0  # detections older than this are ignored
    lidar_window_margin_rad: float = math.radians(2.0)  # widen the box's bearing window by this
    lidar_max_range_m: float = 15.0
    default_object_height_m: float = 1.5
    object_heights_m: tuple[tuple[str, float], ...] = (("person", 1.7), ("forklift", 2.1), ("truck", 2.5))

    def height(self, class_name: str) -> float:
        return dict(self.object_heights_m).get(class_name, self.default_object_height_m)


def wrap(a: float) -> float:
    return math.atan2(math.sin(a), math.cos(a))


def in_zone(zone: DetectionZone, bearing: float) -> bool:
    b = wrap(bearing)
    if zone is DetectionZone.ANY:
        return True
    if zone is DetectionZone.AHEAD:
        return abs(b) <= ZONE_HALF_ANGLE_RAD
    if zone is DetectionZone.BEHIND:
        return abs(b) >= math.pi - ZONE_HALF_ANGLE_RAD
    if zone is DetectionZone.LEFT:
        return ZONE_HALF_ANGLE_RAD < b < math.pi - ZONE_HALF_ANGLE_RAD
    return -math.pi + ZONE_HALF_ANGLE_RAD < b < -ZONE_HALF_ANGLE_RAD


@dataclass(frozen=True)
class Located:
    class_name: str
    score: float
    bearing_rad: float  # base frame
    range_m: float
    from_lidar: bool
    camera: str


def locate(det: Detection, width: int, height: int, camera: str, cam: CameraGeometry,
           scan: Sequence[tuple[float, float]], p: PerceptionParams) -> Located:
    """Bearing and range of one detection. `scan` = LiDAR returns as (bearing, range) in the base frame."""
    half = cam.hfov_rad / 2
    f_px = (width / 2) / math.tan(half)
    cx = det.x + det.w / 2
    b_cam = -math.atan((cx - width / 2) / f_px)  # image x grows to the right = negative bearing
    bearing = wrap(cam.yaw_rad + b_cam)
    left = -math.atan((det.x - width / 2) / f_px)
    right = -math.atan((det.x + det.w - width / 2) / f_px)
    win = abs(left - right) / 2 + p.lidar_window_margin_rad
    hits = sorted(r for a, r in scan if abs(wrap(a - bearing)) <= win and 0.0 < r <= p.lidar_max_range_m)
    if hits:
        rng = hits[len(hits) // 5]  # 20th percentile: the object, not the background behind it
        return Located(det.class_name, det.score, bearing, rng, True, camera)
    h_px = max(det.h, 1.0)
    rng = f_px * p.height(det.class_name) / h_px + cam.x_m
    del height
    return Located(det.class_name, det.score, bearing, rng, False, camera)


@dataclass(frozen=True)
class Effect:
    speed_cap_m_s: float | None = None  # lowest active slow rule
    hold: str = ""  # reason when a stop rule is active
    alarms: frozenset[str] = frozenset()
    active: tuple[str, ...] = ()  # names of the active rules


@dataclass
class RulesEngine:
    rules: list[DetectionRule] = field(default_factory=list)
    cameras: dict[str, CameraGeometry] = field(default_factory=dict)
    params: PerceptionParams = field(default_factory=PerceptionParams)
    _latest: dict[str, tuple[float, DetectionsMsg]] = field(default_factory=dict)
    _scan: list[tuple[float, float]] = field(default_factory=list)
    _last_match: dict[str, tuple[float, Located]] = field(default_factory=dict)
    located: list[Located] = field(default_factory=list)  # last evaluation (also used to annotate ranges)

    def set_rules(self, rules: list[DetectionRule]) -> None:
        self.rules = list(rules)
        self._last_match = {k: v for k, v in self._last_match.items() if k in {r.name for r in rules}}

    def update(self, detections: dict[str, DetectionsMsg], scan: Sequence[tuple[float, float]] | None,
               now: float) -> None:
        for camera, msg in detections.items():
            self._latest[camera] = (now, msg)
        if scan is not None:
            self._scan = list(scan)

    def annotate(self, msg: DetectionsMsg) -> DetectionsMsg:
        """The message with estimated ranges filled in (for the PC's overlay)."""
        cam = self.cameras.get(msg.camera, CameraGeometry())
        dets = [d.model_copy(update={"range_m": round(locate(d, msg.image_width, msg.image_height, msg.camera, cam,
                                                             self._scan, self.params).range_m, 2)})
                for d in msg.detections]
        return msg.model_copy(update={"detections": dets})

    def evaluate(self, now: float) -> Effect:
        self.located = []
        for camera, (t, msg) in self._latest.items():
            if now - t > self.params.max_age_s:
                continue
            cam = self.cameras.get(camera, CameraGeometry())
            self.located += [locate(d, msg.image_width, msg.image_height, camera, cam, self._scan, self.params)
                             for d in msg.detections]
        for rule in self.rules:
            for obj in self.located:
                if (obj.class_name == rule.class_name and obj.score >= rule.min_score and obj.range_m <= rule.within_m
                        and in_zone(rule.zone, obj.bearing_rad)):
                    prev = self._last_match.get(rule.name)
                    if prev is None or now - prev[0] > 0 or obj.range_m < prev[1].range_m:
                        self._last_match[rule.name] = (now, obj)
        caps: list[float] = []
        holds: list[str] = []
        alarms: set[str] = set()
        active: list[str] = []
        for rule in self.rules:
            hit = self._last_match.get(rule.name)
            if hit is None or now - hit[0] > rule.hold_s:
                continue
            active.append(rule.name)
            obj = hit[1]
            if rule.action is DetectionAction.SLOW and rule.speed_m_s is not None:
                caps.append(rule.speed_m_s)
            elif rule.action is DetectionAction.STOP:
                holds.append(f"{obj.class_name} {obj.range_m:.1f} m {rule.zone.value} (rule {rule.name})")
                alarms.add("DETECTION-STOP")
            else:
                alarms.add("DETECTION-ALARM")
        return Effect(min(caps) if caps else None, "; ".join(holds), frozenset(alarms), tuple(active))
