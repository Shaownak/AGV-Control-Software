"""Fleet API side of the agent: Zenoh publications, queryables and subscriptions for one AGV (no ROS).

Rates (docs/fleet_api.md section 2), derived from the agent loop (`loop_hz`, default 20 Hz):
status 10 Hz, scan 5 Hz, sonar 4 Hz, info / path / health 1 Hz, active alarms re-sent every 10 s; events and
alarm changes as they happen; the live map on every SLAM map update while mapping.
A liveliness token `fcs/agv/<id>/alive` is held while the agent runs.

The PC is never required: if no PC is listening, puts go nowhere and the robot keeps working.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from fleet_api import DecodeError, decode, encode, keys
from fleet_api.keys import Topic
from fleet_api.models import (
    AlarmMsg,
    CommandRequest,
    ConfigReply,
    ConfigRequest,
    DetectionsMsg,
    Envelope,
    JournalChunk,
    JournalQuery,
    LiveMapMsg,
    LogChunk,
    LogMsg,
    LogQuery,
    PcHeartbeat,
    ScanMsg,
    SonarMsg,
    StopAllMsg,
    TeleopMsg,
    VideoRequest,
)
from fleet_api.session import ZenohSettings, open_session

from .core import AgentCore
from .system_health import SystemSample

log = logging.getLogger("agv_agent.bridge")
LOG_CHUNK_RECORDS = 500
LIVE_LOG_MIN = ("info", "warning", "error", "critical")


@dataclass(frozen=True)
class BridgeRates:
    loop_hz: float = 20.0
    status_hz: float = 10.0
    scan_hz: float = 5.0
    sonar_hz: float = 4.0
    slow_hz: float = 1.0
    detections_hz: float = 5.0
    alarm_repeat_s: float = 10.0

    def __post_init__(self) -> None:
        for name, value in vars(self).items():
            if value <= 0:
                raise ValueError(f"{name} must be > 0")
        if max(self.status_hz, self.scan_hz, self.sonar_hz) > self.loop_hz:
            raise ValueError("publication rates must not exceed loop_hz")

    def divisor(self, hz: float) -> int:
        return max(1, round(self.loop_hz / hz))


class FleetBridge:
    def __init__(self, core: AgentCore, settings: ZenohSettings, lock: threading.RLock,
                 rates: BridgeRates | None = None, clock: Callable[[], float] = time.time) -> None:
        self.core = core
        self.settings = settings
        self.lock = lock
        self.rates = rates or BridgeRates()
        self.clock = clock
        self.session: Any = None
        self._handles: list[Any] = []
        self._token: Any = None
        self._tick = 0
        self._log_sent = 0
        self.last_pc_heartbeat = 0.0
        self.received_commands = 0

    # ---- lifecycle --------------------------------------------------------------------------------
    def start(self) -> None:
        s = self.session = open_session(self.settings)
        aid = self.core.agv_id
        self._token = s.liveliness().declare_token(keys.agv_key(aid, Topic.ALIVE))
        self._handles = [
            s.declare_queryable(keys.agv_key(aid, Topic.CMD), self._on_cmd),
            s.declare_queryable(keys.agv_key(aid, Topic.CONFIG), self._on_config),
            s.declare_queryable(keys.agv_key(aid, Topic.LOGS), self._on_logs),
            s.declare_queryable(keys.agv_key(aid, Topic.JOURNAL), self._on_journal),
            s.declare_queryable(keys.agv_key(aid, Topic.VIDEO), self._on_video),
            s.declare_subscriber(keys.agv_key(aid, Topic.TELEOP), self._on_teleop),
            s.declare_subscriber(keys.STOP_ALL, self._on_stop_all),
            s.declare_subscriber(keys.PC_HEARTBEAT, self._on_pc_heartbeat),
        ]
        log.info("fleet bridge up for AGV %d (zenoh %s)", aid, self.settings.mode)

    def stop(self) -> None:
        for h in self._handles:
            h.undeclare()
        self._handles = []
        if self._token is not None:
            self._token.undeclare()
            self._token = None
        if self.session is not None:
            self.session.close()
            self.session = None

    # ---- inbound ----------------------------------------------------------------------------------
    def _on_cmd(self, query: Any) -> None:
        try:
            req = decode(query.payload.to_bytes(), CommandRequest)
        except (DecodeError, AttributeError) as exc:
            log.warning("bad command payload: %s", exc)
            return
        with self.lock:
            self.received_commands += 1
            reply = self.core.handle_command(req, self.clock())
            self._flush_outbox()  # the command event goes out before the reply
        query.reply(query.key_expr, encode(reply))

    def _on_config(self, query: Any) -> None:
        try:
            req = decode(query.payload.to_bytes(), ConfigRequest)
        except (DecodeError, AttributeError) as exc:
            log.warning("bad config payload: %s", exc)
            return
        with self.lock:
            try:
                reply = self.core.handle_config(req, self.clock())
            except (ValueError, OSError) as exc:
                reply = ConfigReply(agv_id=self.core.agv_id, request_id=req.request_id, ok=False, message=str(exc))
            self._flush_outbox()
        query.reply(query.key_expr, encode(reply))

    def _on_logs(self, query: Any) -> None:
        try:
            req = decode(query.payload.to_bytes(), LogQuery)
        except (DecodeError, AttributeError):
            return
        with self.lock:
            records = self.core.query_logs(req.since, req.until, req.min_level, req.max_records)
        chunks = [records[i:i + LOG_CHUNK_RECORDS] for i in range(0, len(records), LOG_CHUNK_RECORDS)] or [[]]
        for i, chunk in enumerate(chunks):
            msg = LogChunk(agv_id=self.core.agv_id, request_id=req.request_id, records=chunk,
                           more=i < len(chunks) - 1)
            query.reply(query.key_expr, encode(msg))

    def _on_journal(self, query: Any) -> None:
        """Log upload and sync (P4.2): journal records after the PC's cursor. Reads the journal under its own lock,
        not the agent lock, so a large catch-up never delays the 20 Hz agent loop."""
        try:
            req = decode(query.payload.to_bytes(), JournalQuery)
        except (DecodeError, AttributeError):
            return
        journal = self.core.journal
        if journal is None:
            return  # nothing recorded: the PC times out and keeps its cursor
        records, more = journal.read(req.after_seq, req.max_records, req.kinds)
        msg = JournalChunk(agv_id=self.core.agv_id, request_id=req.request_id, journal_id=journal.journal_id,
                           first_seq=journal.first_seq, last_seq=journal.last_seq, records=records, more=more)
        query.reply(query.key_expr, encode(msg))

    def _on_video(self, query: Any) -> None:
        try:
            req = decode(query.payload.to_bytes(), VideoRequest)
        except (DecodeError, AttributeError):
            return
        with self.lock:
            reply = self.core.handle_video(req, self.clock())
            self._flush_outbox()
        query.reply(query.key_expr, encode(reply))

    def _on_teleop(self, sample: Any) -> None:
        try:
            msg = decode(sample.payload.to_bytes(), TeleopMsg)
        except (DecodeError, AttributeError):
            return
        with self.lock:
            self.core.handle_teleop(msg, self.clock())

    def _on_stop_all(self, sample: Any) -> None:
        try:
            msg = decode(sample.payload.to_bytes(), StopAllMsg)
        except (DecodeError, AttributeError):
            return
        with self.lock:
            self.core.stop_all(msg.user, self.clock())
            self._flush_outbox()

    def _on_pc_heartbeat(self, sample: Any) -> None:
        try:
            hb = decode(sample.payload.to_bytes(), PcHeartbeat)
        except (DecodeError, AttributeError):
            return
        self.last_pc_heartbeat = now = self.clock()  # the AGV never depends on the PC (only manual control does)
        with self.lock:
            self.core.on_pc_heartbeat(hb.instance_id, now, hb.apps)

    # ---- outbound ---------------------------------------------------------------------------------
    def _put(self, topic: Topic, msg: Envelope) -> None:
        if self.session is not None:
            self.session.put(keys.agv_key(self.core.agv_id, topic), encode(msg))

    def _flush_outbox(self) -> None:
        for msg in self.core.drain_outbox():
            self._put(Topic.ALARM if isinstance(msg, AlarmMsg) else Topic.EVENT, msg)

    def _flush_logs(self) -> None:
        records = list(self.core.logs)
        new = records[self._log_sent:] if self._log_sent <= len(records) else records
        if len(records) == self.core.logs.maxlen:
            new = records[-min(len(new), 50):]  # buffer wrapped: send the latest only
        for rec in new:
            if rec.level.value in LIVE_LOG_MIN:
                self._put(Topic.LOG, LogMsg(agv_id=self.core.agv_id, stamp=rec.stamp, record=rec))
        self._log_sent = len(records)

    def publish(self, scan: ScanMsg | None, sonar: SonarMsg | None, sample: SystemSample | None,
                detections: Mapping[str, DetectionsMsg] | None = None,
                live_map: LiveMapMsg | None = None) -> None:
        """Called once per agent loop, after core.tick(), with the lock held by the caller."""
        r, t = self.rates, self._tick
        self._tick += 1
        self._flush_outbox()
        self._flush_logs()
        if t % r.divisor(r.status_hz) == 0:
            self._put(Topic.STATUS, self.core.status())
        if scan is not None and t % r.divisor(r.scan_hz) == 0:
            self._put(Topic.SCAN, scan)
        if live_map is not None:  # given once per SLAM map update
            self._put(Topic.LIVE_MAP, live_map)
        if sonar is not None and t % r.divisor(r.sonar_hz) == 0:
            self._put(Topic.SONAR, sonar)
        if detections and t % r.divisor(r.detections_hz) == 0:
            for camera, msg in detections.items():
                if self.session is not None:
                    self.session.put(keys.agv_key(self.core.agv_id, Topic.DETECTIONS, camera), encode(msg))
        if t % r.divisor(r.slow_hz) == 0:
            self._put(Topic.INFO, self.core.info())
            self._put(Topic.PATH, self.core.path())
            self._put(Topic.HEALTH, self.core.health(sample))
        if t % max(1, round(r.loop_hz * r.alarm_repeat_s)) == 0:
            for alarm in self.core.active_alarm_msgs():
                self._put(Topic.ALARM, alarm)
