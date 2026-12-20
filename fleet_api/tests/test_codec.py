import msgpack
import pytest

from fleet_api import DecodeError, SchemaVersionError, decode, decode_for_key, encode, keys
from fleet_api.models import (
    AgvState,
    AgvStatus,
    CommandName,
    CommandRequest,
    ConfigKind,
    ConfigOp,
    ConfigRequest,
    Pose2D,
    Role,
    ScanMsg,
)


def _status(agv_id: int = 4) -> AgvStatus:
    return AgvStatus(agv_id=agv_id, state=AgvState.RUNNING_MISSION, pose=Pose2D(x=1.5, y=-2.0, theta=0.3))


def test_status_roundtrip() -> None:
    msg = _status()
    out = decode(encode(msg), AgvStatus)
    assert out == msg
    assert out.state is AgvState.RUNNING_MISSION


def test_enums_travel_as_strings() -> None:
    raw = msgpack.unpackb(encode(_status()), raw=False)
    assert raw["state"] == "RUNNING_MISSION"
    assert raw["v"] == 1


def test_unknown_fields_ignored() -> None:
    raw = msgpack.unpackb(encode(_status()), raw=False)
    raw["future_field"] = {"x": 1}
    out = decode(msgpack.packb(raw, use_bin_type=True), AgvStatus)
    assert out.agv_id == 4


def test_version_mismatch_rejected() -> None:
    raw = msgpack.unpackb(encode(_status()), raw=False)
    raw["v"] = 2
    with pytest.raises(SchemaVersionError):
        decode(msgpack.packb(raw, use_bin_type=True), AgvStatus)


@pytest.mark.parametrize("payload", [b"\xc1", msgpack.packb([1, 2, 3]), b""])
def test_garbage_rejected(payload: bytes) -> None:
    with pytest.raises(DecodeError):
        decode(payload, AgvStatus)


def test_schema_violation_rejected() -> None:
    raw = msgpack.unpackb(encode(_status()), raw=False)
    raw["state"] = "FLYING"
    with pytest.raises(DecodeError):
        decode(msgpack.packb(raw, use_bin_type=True), AgvStatus)


def test_decode_for_key_checks_agv_id() -> None:
    payload = encode(_status(agv_id=4))
    assert isinstance(decode_for_key(keys.agv_key(4, keys.Topic.STATUS), payload), AgvStatus)
    with pytest.raises(DecodeError):
        decode_for_key(keys.agv_key(5, keys.Topic.STATUS), payload)


def test_binary_body_roundtrip() -> None:
    req = ConfigRequest(op=ConfigOp.PUT, kind=ConfigKind.MAP, doc_id="m1", body=b"\x89PNG\x00\xff")
    out = decode(encode(req), ConfigRequest)
    assert out.body == b"\x89PNG\x00\xff"


def test_command_request() -> None:
    req = CommandRequest(
        command=CommandName.SET_SPEED_LIMIT, params={"speed_limit_m_s": 0.3}, user="ana", role=Role.OPERATOR
    )
    out = decode(encode(req), CommandRequest)
    assert out.command is CommandName.SET_SPEED_LIMIT and out.params["speed_limit_m_s"] == 0.3
    assert len(out.request_id) == 32


def test_scan_limits() -> None:
    with pytest.raises(ValueError):
        ScanMsg(agv_id=1, angle_min=0.0, angle_increment=0.01, ranges_mm=[0] * 361)


def test_role_order() -> None:
    assert Role.ADMIN.allows(Role.ENGINEER)
    assert not Role.OPERATOR.allows(Role.ENGINEER)


def test_live_map_round_trip_and_old_status() -> None:
    from fleet_api.maps import encode_gray_png
    from fleet_api.models import AgvStatus, LiveMapMsg

    png = encode_gray_png(2, 1, b"\x00\xfe", 1)
    msg = LiveMapMsg(agv_id=3, resolution_m=0.05, width=2, height=1, image_png=png)
    assert decode_for_key("fcs/agv/03/live_map", encode(msg)) == msg
    # A status from an AGV that does not know `mapping` yet still decodes.
    assert AgvStatus.model_validate({"agv_id": 1, "state": "IDLE"}).mapping is False
