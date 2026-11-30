import math

import pytest
from fleet_api.formats import DetectionRule, DetectionRules
from fleet_api.models import Detection, DetectionsMsg

from agv_agent.detection_rules import CameraGeometry, PerceptionParams, RulesEngine, in_zone, locate

W, H = 1280, 720
FRONT = CameraGeometry(0.0)
REAR = CameraGeometry(math.pi)


def box(cls: str, cx: float, h: float, score: float = 0.9, w: float = 100.0) -> Detection:
    return Detection(class_name=cls, score=score, x=cx - w / 2, y=360 - h / 2, w=w, h=h)


def msg(camera: str, *dets: Detection) -> DetectionsMsg:
    return DetectionsMsg(agv_id=1, camera=camera, image_width=W, image_height=H, detections=list(dets))


def rule(**kw: object) -> DetectionRule:
    return DetectionRule.model_validate({"name": "r", "class_name": "person", "zone": "ahead", "within_m": 3.0,
                                         "action": "stop", **kw})


def test_bearing_and_range_from_lidar_or_box_height() -> None:
    p = PerceptionParams()
    d = box("person", 640, 300)
    on_axis = locate(d, W, H, "front", FRONT, [], p)
    assert on_axis.bearing_rad == pytest.approx(0.0) and not on_axis.from_lidar
    f_px = 640 / math.tan(math.radians(30))
    assert on_axis.range_m == pytest.approx(f_px * 1.7 / 300 + 0.30)
    left = locate(box("person", 100, 300), W, H, "front", FRONT, [], p)
    assert left.bearing_rad > 0  # image left = AGV left
    fused = locate(d, W, H, "front", FRONT, [(0.01, 2.2), (0.0, 2.1), (0.02, 9.0), (1.0, 0.5)], p)
    assert fused.from_lidar and fused.range_m == pytest.approx(2.1)  # the object, not the wall behind / beside
    rear = locate(d, W, H, "rear", REAR, [], p)
    assert abs(abs(rear.bearing_rad) - math.pi) < 1e-9


def test_zones() -> None:
    assert in_zone(rule().zone, 0.3) and not in_zone(rule().zone, 1.0)
    assert in_zone(rule(zone="behind").zone, math.pi - 0.2) and in_zone(rule(zone="left").zone, math.pi / 2)
    assert in_zone(rule(zone="right").zone, -math.pi / 2) and in_zone(rule(zone="any").zone, 2.0)


def test_engine_slow_stop_alarm_hold_and_staleness() -> None:
    rules = DetectionRules.model_validate({"version": 1, "rules": [
        {"name": "person-slow", "class_name": "person", "within_m": 6.0, "action": "slow", "speed_m_s": 0.2},
        {"name": "person-stop", "class_name": "person", "within_m": 2.5, "action": "stop", "hold_s": 2.0},
        {"name": "truck-alarm", "class_name": "truck", "zone": "any", "within_m": 10.0, "action": "alarm"},
        {"name": "fork-slow", "class_name": "forklift", "within_m": 10.0, "action": "slow", "speed_m_s": 0.1}]})
    eng = RulesEngine(rules.rules, {"front": FRONT, "rear": REAR})
    eng.update({"front": msg("front", box("person", 640, 300))}, [(0.0, 4.0)], 100.0)
    e = eng.evaluate(100.0)
    assert e.speed_cap_m_s == 0.2 and not e.hold and e.active == ("person-slow",)
    eng.update({"front": msg("front", box("person", 640, 300))}, [(0.0, 1.8)], 100.5)
    e = eng.evaluate(100.5)
    assert e.hold.startswith("person 1.8 m ahead") and "DETECTION-STOP" in e.alarms
    eng.update({"front": msg("front")}, [(0.0, 1.8)], 101.0)
    assert eng.evaluate(101.0).hold  # held for hold_s after the last match
    assert not eng.evaluate(102.6).hold
    eng.update({"rear": msg("rear", box("truck", 640, 400), box("forklift", 640, 400))}, [], 103.0)
    e = eng.evaluate(103.0)
    assert e.alarms == {"DETECTION-ALARM"} and e.speed_cap_m_s is None  # forklift is behind, the rule says ahead
    eng.update({"front": msg("front", box("forklift", 640, 400), box("person", 640, 300, score=0.3))}, [], 104.0)
    assert eng.evaluate(104.0).speed_cap_m_s == 0.1  # low-score person ignored
    assert eng.evaluate(110.0).speed_cap_m_s is None  # stale camera data never keeps a rule active
    annotated = eng.annotate(msg("front", box("person", 640, 300)))
    assert annotated.detections[0].range_m is not None


def test_rule_validation() -> None:
    with pytest.raises(ValueError):
        rule(action="slow")  # needs speed
    with pytest.raises(ValueError):
        rule(action="stop", speed_m_s=0.2)
    with pytest.raises(ValueError):
        rule(action="slow", speed_m_s=0.8)  # above the fleet limit
    with pytest.raises(ValueError):
        DetectionRules.model_validate({"version": 1, "rules": [rule().model_dump(), rule().model_dump()]})
