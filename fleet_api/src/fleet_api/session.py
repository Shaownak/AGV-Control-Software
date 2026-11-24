"""Thin helpers around zenoh-python for fleet API participants (needs the `zenoh` extra)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

DEFAULT_MODE = "peer"


@dataclass(frozen=True)
class ZenohSettings:
    """Zenoh session settings. Peer mode with multicast scouting by default (no router).

    `listen` / `connect` take Zenoh endpoints such as "tcp/0.0.0.0:7447" or "tcp/192.168.10.21:7447".
    """

    mode: str = DEFAULT_MODE
    listen: list[str] = field(default_factory=list)
    connect: list[str] = field(default_factory=list)
    multicast_scouting: bool = True

    def __post_init__(self) -> None:
        if self.mode not in ("peer", "client"):
            raise ValueError(f"mode must be 'peer' or 'client', got {self.mode!r}")


def build_config(settings: ZenohSettings) -> Any:
    import zenoh

    conf = zenoh.Config()
    conf.insert_json5("mode", json.dumps(settings.mode))
    if settings.listen:
        conf.insert_json5("listen/endpoints", json.dumps(settings.listen))
    if settings.connect:
        conf.insert_json5("connect/endpoints", json.dumps(settings.connect))
    conf.insert_json5("scouting/multicast/enabled", json.dumps(settings.multicast_scouting))
    return conf


def open_session(settings: ZenohSettings | None = None) -> Any:
    import zenoh

    return zenoh.open(build_config(settings or ZenohSettings()))
