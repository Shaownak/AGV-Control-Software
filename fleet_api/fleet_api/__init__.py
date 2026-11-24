"""FCS fleet API: the ROS-free PC <-> AGV contract (docs/fleet_api.md)."""

from . import keys
from .codec import DecodeError, SchemaVersionError, decode, decode_for_key, decode_raw, encode
from .version import PACKAGE_VERSION, SCHEMA_VERSION

__all__ = [
    "PACKAGE_VERSION",
    "SCHEMA_VERSION",
    "DecodeError",
    "SchemaVersionError",
    "decode",
    "decode_for_key",
    "decode_raw",
    "encode",
    "keys",
]
