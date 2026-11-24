"""Exclusive manual-control locks, one holder per AGV (safety rule 5). The AGV enforces it too."""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class ControlLock:
    agv_id: int
    session_id: str
    username: str


class ControlLocks:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._held: dict[int, ControlLock] = {}

    @staticmethod
    def new_session_id() -> str:
        return uuid.uuid4().hex

    def holder(self, agv_id: int) -> ControlLock | None:
        with self._lock:
            return self._held.get(agv_id)

    def set(self, lock: ControlLock) -> None:
        with self._lock:
            self._held[lock.agv_id] = lock

    def clear(self, agv_id: int, session_id: str | None = None) -> bool:
        with self._lock:
            cur = self._held.get(agv_id)
            if cur is None or (session_id is not None and cur.session_id != session_id):
                return False
            del self._held[agv_id]
            return True

    def check(self, agv_id: int, session_id: str, username: str) -> bool:
        with self._lock:
            cur = self._held.get(agv_id)
            return cur is not None and cur.session_id == session_id and cur.username == username
