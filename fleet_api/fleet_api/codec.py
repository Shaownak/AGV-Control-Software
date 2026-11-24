"""MessagePack codec for fleet API messages."""

from __future__ import annotations

from enum import Enum
from typing import Any, TypeVar

import msgpack
from pydantic import ValidationError

from .keys import parse_agv_key
from .models import TOPIC_MODELS, Envelope
from .version import SCHEMA_VERSION

T = TypeVar("T", bound=Envelope)


class DecodeError(ValueError):
    """Payload is not valid MessagePack or does not match the schema."""


class SchemaVersionError(DecodeError):
    """Payload has a different schema major version."""


def _default(obj: Any) -> Any:
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, (set, frozenset, tuple)):
        return list(obj)
    raise TypeError(f"cannot encode {type(obj).__name__}")


def encode(msg: Envelope) -> bytes:
    data = msg.model_dump(mode="python", by_alias=True)
    packed: bytes = msgpack.packb(data, default=_default, use_bin_type=True)
    return packed


def decode_raw(payload: bytes) -> dict[str, Any]:
    try:
        obj = msgpack.unpackb(payload, raw=False, strict_map_key=True)
    except (ValueError, msgpack.ExtraData, msgpack.FormatError, msgpack.StackError) as exc:
        raise DecodeError(f"invalid MessagePack: {exc}") from exc
    if not isinstance(obj, dict):
        raise DecodeError(f"expected a map, got {type(obj).__name__}")
    version = obj.get("v")
    if version != SCHEMA_VERSION:
        raise SchemaVersionError(f"schema version {version!r} != {SCHEMA_VERSION}")
    return obj


def decode(payload: bytes, model: type[T]) -> T:
    obj = decode_raw(payload)
    try:
        return model.model_validate(obj)
    except ValidationError as exc:
        raise DecodeError(f"{model.__name__}: {exc}") from exc


def decode_for_key(key: str, payload: bytes) -> Envelope:
    """Decode a per-AGV publication, choosing the model from the key's topic."""
    parsed = parse_agv_key(key)
    model = TOPIC_MODELS.get(parsed.topic.value)
    if model is None:
        raise DecodeError(f"no publication model for key {key!r}")
    msg = decode(payload, model)
    agv_id = getattr(msg, "agv_id", None)
    if agv_id is not None and agv_id != parsed.agv_id:
        raise DecodeError(f"agv_id {agv_id} does not match key {key!r}")
    return msg
