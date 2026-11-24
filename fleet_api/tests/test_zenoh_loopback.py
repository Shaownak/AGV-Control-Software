"""End-to-end check over a real Zenoh session (pub/sub + queryable) on loopback."""

import threading
import time

import pytest

zenoh = pytest.importorskip("zenoh")

from fleet_api import decode, encode, keys  # noqa: E402
from fleet_api.models import (  # noqa: E402
    AgvState,
    AgvStatus,
    CommandName,
    CommandReply,
    CommandRequest,
    Role,
)
from fleet_api.session import ZenohSettings, open_session  # noqa: E402

PORT = 17_447
TIMEOUT_S = 5.0


@pytest.fixture
def sessions():  # type: ignore[no-untyped-def]
    a = open_session(ZenohSettings(listen=[f"tcp/127.0.0.1:{PORT}"], multicast_scouting=False))
    b = open_session(ZenohSettings(connect=[f"tcp/127.0.0.1:{PORT}"], multicast_scouting=False))
    time.sleep(0.5)
    yield a, b
    b.close()
    a.close()


def test_pub_sub_and_query(sessions) -> None:  # type: ignore[no-untyped-def]
    agv, pc = sessions
    got: list[AgvStatus] = []
    done = threading.Event()

    def on_sample(sample) -> None:  # type: ignore[no-untyped-def]
        got.append(decode(sample.payload.to_bytes(), AgvStatus))
        done.set()

    sub = pc.declare_subscriber(keys.agv_wildcard(keys.Topic.STATUS), on_sample)

    def on_query(query) -> None:  # type: ignore[no-untyped-def]
        req = decode(query.payload.to_bytes(), CommandRequest)
        reply = CommandReply(agv_id=2, request_id=req.request_id, ok=True, state=AgvState.PAUSED)
        query.reply(query.key_expr, encode(reply))

    qbl = agv.declare_queryable(keys.agv_key(2, keys.Topic.CMD), on_query)
    time.sleep(0.5)

    deadline = time.time() + TIMEOUT_S
    while not done.is_set() and time.time() < deadline:
        agv.put(keys.agv_key(2, keys.Topic.STATUS), encode(AgvStatus(agv_id=2, state=AgvState.IDLE)))
        done.wait(0.2)
    assert got and got[0].agv_id == 2 and got[0].state is AgvState.IDLE

    req = CommandRequest(command=CommandName.PAUSE, user="t", role=Role.OPERATOR)
    replies = list(pc.get(keys.agv_key(2, keys.Topic.CMD), payload=encode(req), timeout=TIMEOUT_S))
    ok = [r.ok for r in replies if r.ok is not None]
    assert ok, "no reply"
    reply = decode(ok[0].payload.to_bytes(), CommandReply)
    assert reply.request_id == req.request_id and reply.state is AgvState.PAUSED
    sub.undeclare()
    qbl.undeclare()
