"""ControlLocks: live sockets and the idle limit that marks a lock abandoned."""

from __future__ import annotations

import pytest

from fcs_server.control import STATUS_CONFIRM_S, ControlLock, ControlLocks


class Clock:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t


def test_abandoned_only_without_socket_after_idle_limit() -> None:
    clock = Clock()
    locks = ControlLocks(idle_release_s=10.0, clock=clock)
    locks.set(ControlLock(1, "s1", "olga"))
    assert not locks.is_abandoned(1)
    clock.t += 11
    assert locks.is_abandoned(1) and locks.is_abandoned(1, "s1")
    assert not locks.is_abandoned(1, "other")
    locks.attach(1, "s1")
    assert locks.is_live(1) and not locks.is_abandoned(1)
    clock.t += 60  # an open socket keeps the lock however long it is quiet
    assert not locks.is_abandoned(1)
    locks.detach(1, "s1")
    assert not locks.is_live(1) and not locks.is_abandoned(1)  # idle time counts from the close
    clock.t += 10.5
    assert locks.is_abandoned(1)


def test_sockets_of_an_old_session_do_not_count() -> None:
    locks = ControlLocks()
    locks.set(ControlLock(1, "s1", "olga"))
    locks.attach(1, "stale")
    assert not locks.is_live(1)
    locks.attach(1, "s1")
    locks.set(ControlLock(1, "s2", "olga"))  # a new lock starts with no sockets
    assert not locks.is_live(1)
    assert locks.clear(1, "s2") and locks.holder(1) is None and not locks.is_abandoned(1)


def test_idle_limit_validated() -> None:
    with pytest.raises(ValueError):
        ControlLocks(idle_release_s=0)


def test_status_older_than_the_lock_is_not_trusted_for_a_short_time() -> None:
    clock = Clock()
    locks = ControlLocks(clock=clock)
    assert not locks.awaiting_status(1, 50.0)  # no lock
    locks.set(ControlLock(1, "s1", "olga", agv_stamp=50.0))
    assert locks.awaiting_status(1, 49.9)
    assert not locks.awaiting_status(1, 50.1)  # sent after the grant: the AGV's own view counts
    clock.t += STATUS_CONFIRM_S + 0.1
    assert not locks.awaiting_status(1, 49.9)  # AGV clock set back: do not wait for good
