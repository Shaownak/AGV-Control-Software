"""The PC heartbeat says how many apps are open: an AGV that maps by itself stops when nobody watches."""

from typing import Any

from fleet_api import decode
from fleet_api.models import PcHeartbeat

from fcs_server.app import build_state
from fcs_server.config import Settings


def test_heartbeat_counts_open_apps(tmp_path: Any, monkeypatch: Any) -> None:
    state = build_state(Settings(data_dir=tmp_path, pc_heartbeat_hz=10.0))
    sent: list[int | None] = []

    class Session:
        def put(self, _key: str, payload: bytes) -> None:
            sent.append(decode(payload, PcHeartbeat).apps)
            state.hub._clients.add(object())  # type: ignore[arg-type]  # an app connects
            if len(sent) == 2:
                state.fleet._stop.set()

    state.fleet.session = Session()
    state.fleet._heartbeat()
    assert sent == [0, 1]
