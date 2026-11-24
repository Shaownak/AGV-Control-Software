import pytest

from fleet_api import keys
from fleet_api.keys import Topic


def test_segment_padding() -> None:
    assert keys.agv_segment(7) == "07"
    assert keys.agv_segment(10) == "10"
    assert keys.agv_segment(123) == "123"


@pytest.mark.parametrize("bad", [0, 1000, -1])
def test_agv_id_range(bad: int) -> None:
    with pytest.raises(ValueError):
        keys.agv_segment(bad)


def test_agv_id_type() -> None:
    with pytest.raises(TypeError):
        keys.agv_segment(True)


def test_key_roundtrip() -> None:
    k = keys.agv_key(3, Topic.STATUS)
    assert k == "fcs/agv/03/status"
    parsed = keys.parse_agv_key(k)
    assert parsed.agv_id == 3 and parsed.topic is Topic.STATUS and parsed.camera is None


def test_detections_key() -> None:
    k = keys.agv_key(12, Topic.DETECTIONS, camera="front")
    assert k == "fcs/agv/12/detections/front"
    assert keys.parse_agv_key(k).camera == "front"
    with pytest.raises(ValueError):
        keys.agv_key(12, Topic.DETECTIONS)
    with pytest.raises(ValueError):
        keys.agv_key(12, Topic.STATUS, camera="front")


@pytest.mark.parametrize(
    "bad",
    [
        "fcs/agv/3/status",
        "fcs/agv/03/nope",
        "other/agv/03/status",
        "fcs/agv/03",
        "fcs/agv/03/status/x",
        "fcs/agv/007/status",
    ],
)
def test_parse_rejects(bad: str) -> None:
    with pytest.raises(ValueError):
        keys.parse_agv_key(bad)


def test_wildcards_and_namespace() -> None:
    assert keys.agv_wildcard(Topic.STATUS) == "fcs/agv/*/status"
    assert keys.agv_wildcard(Topic.DETECTIONS) == "fcs/agv/*/detections/*"
    assert keys.agv_all(5) == "fcs/agv/05/**"
    assert keys.ros_namespace(5) == "/agv_05"
