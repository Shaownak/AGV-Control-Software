"""Exclusive manual-control locks, one holder per AGV (safety rule 5). The AGV enforces it too.

A lock is *live* while a teleop WebSocket of its holder is open. A lock with no open socket for longer than
`idle_release_s` is *abandoned* (the app was closed, reloaded or crashed without releasing), and the backend
may release it so the AGV does not stay locked to a dead session.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass

DEFAULT_IDLE_RELEASE_S = 10.0
STATUS_CONFIRM_S = 2.0  # longest wait for an AGV status newer than the lock (statuses come at 10 Hz)


@dataclass(frozen=True)
class ControlLock:
    agv_id: int
    session_id: str
    username: str
    agv_stamp: float = 0.0  # AGV clock (Unix seconds) when it granted the lock


class ControlLocks:
    def __init__(
        self, idle_release_s: float = DEFAULT_IDLE_RELEASE_S, clock: Callable[[], float] = time.monotonic
    ) -> None:
        if idle_release_s <= 0:
            raise ValueError("idle_release_s must be > 0")
        self.idle_release_s = idle_release_s
        self._clock = clock
        self._lock = threading.Lock()
        self._held: dict[int, ControlLock] = {}
        self._sockets: dict[int, int] = {}  # open teleop sockets of the current holder
        self._granted: dict[int, float] = {}  # when the lock was set (clock seconds)
        self._active: dict[int, float] = {}  # last acquire / socket activity (clock seconds)

    @staticmethod
    def new_session_id() -> str:
        return uuid.uuid4().hex

    def holder(self, agv_id: int) -> ControlLock | None:
        with self._lock:
            return self._held.get(agv_id)

    def set(self, lock: ControlLock) -> None:
        with self._lock:
            self._held[lock.agv_id] = lock
            self._sockets[lock.agv_id] = 0
            self._granted[lock.agv_id] = self._active[lock.agv_id] = self._clock()

    def clear(self, agv_id: int, session_id: str | None = None) -> bool:
        with self._lock:
            cur = self._held.get(agv_id)
            if cur is None or (session_id is not None and cur.session_id != session_id):
                return False
            del self._held[agv_id]
            self._sockets.pop(agv_id, None)
            self._active.pop(agv_id, None)
            self._granted.pop(agv_id, None)
            return True

    def check(self, agv_id: int, session_id: str, username: str) -> bool:
        with self._lock:
            cur = self._held.get(agv_id)
            return cur is not None and cur.session_id == session_id and cur.username == username

    def _matches(self, agv_id: int, session_id: str) -> bool:
        cur = self._held.get(agv_id)
        return cur is not None and cur.session_id == session_id

    def attach(self, agv_id: int, session_id: str) -> None:
        """A teleop socket of the holder opened."""
        with self._lock:
            if self._matches(agv_id, session_id):
                self._sockets[agv_id] = self._sockets.get(agv_id, 0) + 1
                self._active[agv_id] = self._clock()

    def touch(self, agv_id: int, session_id: str) -> None:
        with self._lock:
            if self._matches(agv_id, session_id):
                self._active[agv_id] = self._clock()

    def detach(self, agv_id: int, session_id: str) -> None:
        """A teleop socket of the holder closed."""
        with self._lock:
            if self._matches(agv_id, session_id):
                self._sockets[agv_id] = max(0, self._sockets.get(agv_id, 0) - 1)
                self._active[agv_id] = self._clock()

    def awaiting_status(self, agv_id: int, status_stamp: float) -> bool:
        """The AGV status stamped `status_stamp` (AGV clock) is from before the lock was granted, so it cannot
        show the holder yet. Limited to STATUS_CONFIRM_S, in case the AGV clock was set back (reboot, NTP)."""
        with self._lock:
            cur = self._held.get(agv_id)
            if cur is None or status_stamp > cur.agv_stamp:
                return False
            return self._clock() - self._granted[agv_id] <= STATUS_CONFIRM_S

    def is_live(self, agv_id: int) -> bool:
        """The holder has a teleop socket open."""
        with self._lock:
            return self._sockets.get(agv_id, 0) > 0

    def is_abandoned(self, agv_id: int, session_id: str | None = None) -> bool:
        """Held (by `session_id`, if given), no socket open, and idle for longer than `idle_release_s`."""
        with self._lock:
            cur = self._held.get(agv_id)
            if cur is None or (session_id is not None and cur.session_id != session_id):
                return False
            if self._sockets.get(agv_id, 0) > 0:
                return False
            return self._clock() - self._active.get(agv_id, 0.0) > self.idle_release_s
