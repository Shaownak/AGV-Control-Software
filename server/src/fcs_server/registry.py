"""In-memory fleet registry: latest data per AGV and online/offline tracking. Thread-safe.

Written from Zenoh callback threads, read by the asyncio telemetry hub and REST handlers.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from fleet_api.models import AgvInfo, AgvStatus, AlarmMsg, Envelope

STREAMS = ("path", "scan", "health", "sonar", "detections")


@dataclass
class AgvEntry:
    agv_id: int
    info: AgvInfo | None = None
    status: AgvStatus | None = None
    status_rx: float = 0.0  # monotonic receive time of the last status
    status_seq: int = 0
    alive: bool | None = None  # Zenoh liveliness token; None = not reported yet
    online: bool = False
    streams: dict[str, Envelope] = field(default_factory=dict)  # "scan", "detections:front", ...
    stream_seq: dict[str, int] = field(default_factory=dict)
    stream_rx: dict[str, float] = field(default_factory=dict)  # monotonic receive time per stream
    alarms: dict[str, AlarmMsg] = field(default_factory=dict)
    display_name: str = ""

    @property
    def name(self) -> str:
        if self.display_name:
            return self.display_name
        return self.info.name if self.info else f"AGV-{self.agv_id:02d}"


class Registry:
    def __init__(
        self, stale_after_s: float, offline_timeout_s: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.stale_after_s = stale_after_s
        self.offline_timeout_s = offline_timeout_s
        self.clock = clock
        self._lock = threading.Lock()
        self._agvs: dict[int, AgvEntry] = {}

    def _entry(self, agv_id: int) -> AgvEntry:
        e = self._agvs.get(agv_id)
        if e is None:
            e = self._agvs[agv_id] = AgvEntry(agv_id)
        return e

    # ------------------------------------------------------------ writers

    def update_status(self, msg: AgvStatus) -> None:
        with self._lock:
            e = self._entry(msg.agv_id)
            e.status = msg
            e.status_rx = self.clock()
            e.status_seq += 1
            if not msg.mapping:  # mapping ended (or the AGV restarted): its live map is no longer valid
                e.streams.pop("live_map", None)

    def update_info(self, msg: AgvInfo) -> bool:
        """Returns True if the info changed in a way worth persisting."""
        with self._lock:
            e = self._entry(msg.agv_id)
            changed = e.info is None or (e.info.name, e.info.sw_version, e.info.model) != (
                msg.name,
                msg.sw_version,
                msg.model,
            )
            e.info = msg
            return changed

    def update_stream(self, agv_id: int, stream: str, msg: Envelope) -> None:
        with self._lock:
            e = self._entry(agv_id)
            e.streams[stream] = msg
            e.stream_seq[stream] = e.stream_seq.get(stream, 0) + 1
            e.stream_rx[stream] = self.clock()

    def update_alarm(self, msg: AlarmMsg) -> None:
        with self._lock:
            e = self._entry(msg.agv_id)
            if msg.active:
                e.alarms[msg.code] = msg
            else:
                e.alarms.pop(msg.code, None)

    def set_alive(self, agv_id: int, alive: bool) -> None:
        with self._lock:
            self._entry(agv_id).alive = alive

    def set_display_name(self, agv_id: int, name: str) -> None:
        with self._lock:
            self._entry(agv_id).display_name = name

    def tick(self) -> list[tuple[int, bool]]:
        """Recompute online flags; returns [(agv_id, now_online)] for every change."""
        now = self.clock()
        changes = []
        with self._lock:
            for e in self._agvs.values():
                recent = e.status is not None and now - e.status_rx < self.offline_timeout_s
                online = recent and e.alive is not False
                if online != e.online:
                    e.online = online
                    changes.append((e.agv_id, online))
        return changes

    # ------------------------------------------------------------ readers

    def ids(self) -> list[int]:
        with self._lock:
            return sorted(self._agvs)

    def exists(self, agv_id: int) -> bool:
        with self._lock:
            return agv_id in self._agvs

    def is_online(self, agv_id: int) -> bool:
        with self._lock:
            e = self._agvs.get(agv_id)
            return bool(e and e.online)

    def status_since(self, seen: dict[int, int]) -> list[tuple[int, int, AgvStatus, bool]]:
        """Statuses newer than `seen[agv_id]`: [(agv_id, seq, status, stale)]."""
        now = self.clock()
        out = []
        with self._lock:
            for e in self._agvs.values():
                if e.status is not None and e.status_seq > seen.get(e.agv_id, 0):
                    out.append((e.agv_id, e.status_seq, e.status, now - e.status_rx > self.stale_after_s))
        return out

    def streams_since(
        self, wanted: set[str], seen: dict[tuple[int, str], int]
    ) -> list[tuple[int, str, int, Envelope]]:
        """Stream messages newer than seen. `wanted` holds "scan:3", "path:*", "detections:*" ..."""
        out = []
        with self._lock:
            for e in self._agvs.values():
                for stream, msg in e.streams.items():
                    base = stream.split(":", 1)[0]
                    if f"{base}:{e.agv_id}" not in wanted and f"{base}:*" not in wanted:
                        continue
                    seq = e.stream_seq.get(stream, 0)
                    if seq > seen.get((e.agv_id, stream), 0):
                        out.append((e.agv_id, stream, seq, msg))
        return out

    def stream(self, agv_id: int, stream: str) -> tuple[Envelope | None, float | None]:
        """Latest message of a stream and its age in seconds (None, None if never received)."""
        with self._lock:
            e = self._agvs.get(agv_id)
            if e is None or stream not in e.streams:
                return None, None
            return e.streams[stream], self.clock() - e.stream_rx.get(stream, 0.0)

    def status_and_alarms(self, agv_id: int) -> tuple[AgvStatus | None, list[AlarmMsg]]:
        with self._lock:
            e = self._agvs.get(agv_id)
            if e is None:
                return None, []
            return e.status, list(e.alarms.values())

    def view(self, agv_id: int) -> dict[str, Any] | None:
        with self._lock:
            e = self._agvs.get(agv_id)
            return None if e is None else self._view(e)

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self._view(e) for e in sorted(self._agvs.values(), key=lambda x: x.agv_id)]

    def _view(self, e: AgvEntry) -> dict[str, Any]:
        age = self.clock() - e.status_rx if e.status is not None else None
        return {
            "agv_id": e.agv_id,
            "name": e.name,
            "online": e.online,
            "stale": age is None or age > self.stale_after_s,
            "status_age_s": age,
            "info": e.info.model_dump(mode="json") if e.info else None,
            "status": e.status.model_dump(mode="json") if e.status else None,
            "active_alarms": [a.model_dump(mode="json") for a in e.alarms.values()],
        }
