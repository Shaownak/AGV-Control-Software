"""Runs N SimAgv instances and exposes each one on the fleet API over Zenoh."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fleet_api import DecodeError, decode, encode, keys
from fleet_api.formats import MissionProgram, RouteGraph
from fleet_api.journal import Journal
from fleet_api.keys import Topic
from fleet_api.models import (
    CommandReply,
    CommandRequest,
    ConfigReply,
    ConfigRequest,
    Envelope,
    JournalChunk,
    JournalQuery,
    LogChunk,
    LogQuery,
    StopAllMsg,
    TeleopMsg,
    VideoReply,
    VideoRequest,
)
from fleet_api.session import ZenohSettings, open_session

from .sensors import Room
from .sim_agv import FaultKind, SimAgv, SimParams

log = logging.getLogger("fake_agv")

LOG_CHUNK_RECORDS = 500


@dataclass(frozen=True)
class FleetRates:
    sim_hz: float = 50.0
    status_hz: float = 10.0
    scan_hz: float = 5.0
    sonar_hz: float = 4.0
    slow_hz: float = 1.0  # info, path, health
    alarm_repeat_s: float = 10.0
    live_map_period_s: float = 2.0  # while mapping, as slam_toolbox updates its map

    def __post_init__(self) -> None:
        for name, value in vars(self).items():
            if value <= 0:
                raise ValueError(f"{name} must be > 0")
        if self.status_hz > self.sim_hz:
            raise ValueError("status_hz must not exceed sim_hz")


@dataclass(frozen=True)
class ScheduledFault:
    agv_id: int
    kind: FaultKind
    at_s: float
    clear_after_s: float | None = None


@dataclass
class _AgvIo:
    agv: SimAgv
    online: bool = True
    token: Any = None
    handles: list[Any] = field(default_factory=list)


class FakeFleet:
    def __init__(
        self,
        agvs: list[SimAgv],
        settings: ZenohSettings,
        rates: FleetRates | None = None,
        faults: list[ScheduledFault] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.rates = rates or FleetRates()
        self.settings = settings
        self.clock = clock
        self.io = {a.agv_id: _AgvIo(a) for a in agvs}
        self.timeline: list[tuple[float, int, FaultKind, bool]] = []  # (elapsed_s, agv, kind, inject)
        for f in faults or []:
            self.timeline.append((f.at_s, f.agv_id, f.kind, True))
            if f.clear_after_s is not None:
                self.timeline.append((f.at_s + f.clear_after_s, f.agv_id, f.kind, False))
        self.timeline.sort(key=lambda t: (t[0], not t[3]))
        self.lock = threading.RLock()
        self.session: Any = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._global: list[Any] = []

    # ------------------------------------------------------------ lifecycle

    def start(self) -> None:
        self.session = open_session(self.settings)
        self._global.append(self.session.declare_subscriber(keys.STOP_ALL, self._on_stop_all))
        for agv_id in self.io:
            self._declare(agv_id)
        self._thread = threading.Thread(target=self._loop, name="fake_agv", daemon=True)
        self._thread.start()
        log.info("fake fleet started with %d AGVs", len(self.io))

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)
        with self.lock:
            for agv_id in list(self.io):
                self._undeclare(agv_id)
            for h in self._global:
                h.undeclare()
            self._global.clear()
        if self.session is not None:
            self.session.close()
            self.session = None

    def _declare(self, agv_id: int) -> None:
        io = self.io[agv_id]
        s = self.session
        io.token = s.liveliness().declare_token(keys.agv_key(agv_id, Topic.ALIVE))
        io.handles = [
            s.declare_queryable(keys.agv_key(agv_id, Topic.CMD), lambda q, a=agv_id: self._on_cmd(a, q)),
            s.declare_queryable(
                keys.agv_key(agv_id, Topic.CONFIG), lambda q, a=agv_id: self._on_config(a, q)
            ),
            s.declare_queryable(keys.agv_key(agv_id, Topic.LOGS), lambda q, a=agv_id: self._on_logs(a, q)),
            s.declare_queryable(
                keys.agv_key(agv_id, Topic.JOURNAL), lambda q, a=agv_id: self._on_journal(a, q)
            ),
            s.declare_queryable(keys.agv_key(agv_id, Topic.VIDEO), lambda q, a=agv_id: self._on_video(a, q)),
            s.declare_subscriber(
                keys.agv_key(agv_id, Topic.TELEOP), lambda smp, a=agv_id: self._on_teleop(a, smp)
            ),
        ]
        io.online = True

    def _undeclare(self, agv_id: int) -> None:
        io = self.io[agv_id]
        for h in io.handles:
            h.undeclare()
        io.handles = []
        if io.token is not None:
            io.token.undeclare()
            io.token = None
        io.online = False

    def set_online(self, agv_id: int, online: bool) -> None:
        """Simulate the AGV dropping off / returning to the network (the robot itself keeps running)."""
        with self.lock:
            io = self.io[agv_id]
            if online and not io.online:
                self._declare(agv_id)
            elif not online and io.online:
                self._undeclare(agv_id)

    # ------------------------------------------------------------ zenoh callbacks

    def _on_cmd(self, agv_id: int, query: Any) -> None:
        try:
            req = decode(query.payload.to_bytes(), CommandRequest)
        except (DecodeError, AttributeError) as exc:
            log.warning("agv %d: bad command payload: %s", agv_id, exc)
            return
        with self.lock:
            reply: CommandReply = self.io[agv_id].agv.handle_command(req, self.clock())
        query.reply(query.key_expr, encode(reply))
        if req.command.value == "reboot":
            self._schedule_reboot(agv_id)

    def _schedule_reboot(self, agv_id: int) -> None:
        def cycle() -> None:
            self.set_online(agv_id, False)
            time.sleep(2.0)
            self.set_online(agv_id, True)

        threading.Thread(target=cycle, daemon=True).start()

    def _on_config(self, agv_id: int, query: Any) -> None:
        try:
            req = decode(query.payload.to_bytes(), ConfigRequest)
        except (DecodeError, AttributeError) as exc:
            log.warning("agv %d: bad config payload: %s", agv_id, exc)
            return
        with self.lock:
            try:
                reply: ConfigReply = self.io[agv_id].agv.handle_config(req, self.clock())
            except ValueError as exc:  # pydantic validation of the document
                reply = ConfigReply(agv_id=agv_id, request_id=req.request_id, ok=False, message=str(exc))
        query.reply(query.key_expr, encode(reply))

    def _on_logs(self, agv_id: int, query: Any) -> None:
        try:
            req = decode(query.payload.to_bytes(), LogQuery)
        except (DecodeError, AttributeError):
            return
        with self.lock:
            records = self.io[agv_id].agv.query_logs(req.since, req.until, req.min_level, req.max_records)
        chunks = [records[i : i + LOG_CHUNK_RECORDS] for i in range(0, len(records), LOG_CHUNK_RECORDS)] or [
            []
        ]
        for i, chunk in enumerate(chunks):
            msg = LogChunk(agv_id=agv_id, request_id=req.request_id, records=chunk, more=i < len(chunks) - 1)
            query.reply(query.key_expr, encode(msg))

    def _on_journal(self, agv_id: int, query: Any) -> None:
        try:
            req = decode(query.payload.to_bytes(), JournalQuery)
        except (DecodeError, AttributeError):
            return
        journal = self.io[agv_id].agv.journal
        if journal is None:
            return
        records, more = journal.read(req.after_seq, req.max_records, req.kinds)
        msg = JournalChunk(
            agv_id=agv_id,
            request_id=req.request_id,
            journal_id=journal.journal_id,
            first_seq=journal.first_seq,
            last_seq=journal.last_seq,
            records=records,
            more=more,
        )
        query.reply(query.key_expr, encode(msg))

    def _on_video(self, agv_id: int, query: Any) -> None:
        try:
            req = decode(query.payload.to_bytes(), VideoRequest)
        except (DecodeError, AttributeError):
            return
        reply = VideoReply(
            agv_id=agv_id,
            request_id=req.request_id,
            ok=False,
            message="fake_agv has no video; use a real AGV or the Gazebo sim",
        )
        query.reply(query.key_expr, encode(reply))

    def _on_teleop(self, agv_id: int, sample: Any) -> None:
        try:
            msg = decode(sample.payload.to_bytes(), TeleopMsg)
        except (DecodeError, AttributeError):
            return
        with self.lock:
            self.io[agv_id].agv.handle_teleop(msg, self.clock())

    def _on_stop_all(self, sample: Any) -> None:
        try:
            msg = decode(sample.payload.to_bytes(), StopAllMsg)
        except (DecodeError, AttributeError):
            return
        with self.lock:
            for io in self.io.values():
                if io.online and not io.agv.estop_latched:
                    io.agv.stop_all(msg.user, self.clock())

    # ------------------------------------------------------------ main loop

    def _put(self, key: str, msg: Envelope) -> None:
        self.session.put(key, encode(msg))

    def _loop(self) -> None:
        r = self.rates
        dt = 1.0 / r.sim_hz
        start = self.clock()
        tick = 0
        div_status = max(1, round(r.sim_hz / r.status_hz))
        div_scan = max(1, round(r.sim_hz / r.scan_hz))
        div_map = max(1, round(r.sim_hz * r.live_map_period_s))
        div_sonar = max(1, round(r.sim_hz / r.sonar_hz))
        div_slow = max(1, round(r.sim_hz / r.slow_hz))
        div_alarm = max(1, round(r.sim_hz * r.alarm_repeat_s))
        next_t = time.monotonic()
        while not self._stop.is_set():
            now = self.clock()
            with self.lock:
                self._apply_faults(now - start)
                positions = {i: (io.agv.x, io.agv.y) for i, io in self.io.items()}
                for agv_id, io in self.io.items():
                    peers = [p for j, p in positions.items() if j != agv_id]
                    io.agv.step(dt, now, peers)
                    if not io.online:
                        io.agv.drain_outbox()  # the real agent would buffer; logs remain queryable
                        continue
                    try:
                        self._publish(
                            io, tick, peers, div_status, div_scan, div_map, div_sonar, div_slow, div_alarm
                        )
                    except Exception:
                        log.exception("publish failed for AGV %d", agv_id)
            tick += 1
            next_t += dt
            delay = next_t - time.monotonic()
            if delay > 0:
                self._stop.wait(delay)
            else:
                next_t = time.monotonic()

    def _publish(
        self,
        io: _AgvIo,
        tick: int,
        peers: list[tuple[float, float]],
        div_status: int,
        div_scan: int,
        div_map: int,
        div_sonar: int,
        div_slow: int,
        div_alarm: int,
    ) -> None:
        a = io.agv
        aid = a.agv_id
        for msg in a.drain_outbox():
            topic = Topic.ALARM if msg.__class__.__name__ == "AlarmMsg" else Topic.EVENT
            self._put(keys.agv_key(aid, topic), msg)
        if tick % div_status == 0:
            self._put(keys.agv_key(aid, Topic.STATUS), a.status())
        if tick % div_scan == 0 and (scan := a.scan(peers)) is not None:
            self._put(keys.agv_key(aid, Topic.SCAN), scan)
        if tick % div_map == 0 and (live := a.live_map()) is not None:
            self._put(keys.agv_key(aid, Topic.LIVE_MAP), live)
        if tick % div_sonar == 0 and (sonar := a.sonar(peers)) is not None:
            self._put(keys.agv_key(aid, Topic.SONAR), sonar)
        if tick % div_slow == 0:
            self._put(keys.agv_key(aid, Topic.INFO), a.info())
            self._put(keys.agv_key(aid, Topic.PATH), a.path())
            self._put(keys.agv_key(aid, Topic.HEALTH), a.health())
        if tick % div_alarm == 0:
            for alarm in a.active_alarm_msgs():
                self._put(keys.agv_key(aid, Topic.ALARM), alarm)

    def _apply_faults(self, elapsed: float) -> None:
        while self.timeline and self.timeline[0][0] <= elapsed:
            _, agv_id, kind, inject = self.timeline.pop(0)
            io = self.io.get(agv_id)
            if io is None:
                log.warning("fault for unknown AGV %d ignored", agv_id)
                continue
            log.info("AGV %d: %s fault %s", agv_id, "inject" if inject else "clear", kind.value)
            if kind is FaultKind.COMM_DROP:
                (self._undeclare if inject else self._declare)(agv_id)
            if inject:
                io.agv.inject_fault(kind)
            else:
                io.agv.clear_fault(kind)


def build_fleet(
    count: int,
    graph: RouteGraph,
    missions: list[MissionProgram],
    poses: list[tuple[float, float, float]],
    now: float,
    room: Room,
    params: SimParams | None = None,
    journal_dir: Path | None = None,
) -> list[SimAgv]:
    """`journal_dir`: each AGV journals to <journal_dir>/agv_<id> (None = no journal)."""
    agvs = []
    for i in range(count):
        agv_id = i + 1
        agv = SimAgv(agv_id, f"AGV-{agv_id:02d}", poses[i % len(poses)], now, params=params, room=room)
        if journal_dir is not None:
            agv.journal = Journal(journal_dir / f"agv_{agv_id:02d}")
        agv.load_local(graph, missions)
        agvs.append(agv)
    return agvs
