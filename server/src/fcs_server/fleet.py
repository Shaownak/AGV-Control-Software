"""The backend's only connection to the AGVs: the fleet API over Zenoh (zenoh-python, no ROS)."""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Callable
from typing import Any

from fleet_api import DecodeError, decode, decode_for_key, encode, keys
from fleet_api.faults import lookup
from fleet_api.keys import Topic
from fleet_api.models import (
    AgvInfo,
    AgvStatus,
    AlarmMsg,
    CommandName,
    CommandReply,
    CommandRequest,
    ConfigReply,
    ConfigRequest,
    DetectionsMsg,
    EventMsg,
    HealthReport,
    JournalChunk,
    JournalQuery,
    LiveMapMsg,
    LogChunk,
    LogQuery,
    LogRecord,
    PathMsg,
    PcHeartbeat,
    ScanMsg,
    SonarMsg,
    StopAllMsg,
    TeleopMsg,
    VideoReply,
    VideoRequest,
)
from fleet_api.session import ZenohSettings, open_session

from .config import Settings
from .registry import Registry
from .store import Store

log = logging.getLogger(__name__)

PostFn = Callable[[dict[str, Any]], None]
STOP_ALL_REPEATS = 5
STOP_ALL_INTERVAL_S = 0.1
BACKEND_VERSION = "fcs_server 0.1.0"
SUBSCRIBED_TOPICS = (
    Topic.INFO,
    Topic.STATUS,
    Topic.PATH,
    Topic.SCAN,
    Topic.LIVE_MAP,
    Topic.SONAR,
    Topic.HEALTH,
    Topic.ALARM,
    Topic.EVENT,
    Topic.DETECTIONS,
)


# Commands whose reply depends on slow work on the AGV (saving a SLAM map, restarting navigation, running the
# self-test). They get the config timeout instead of the 2 s command timeout.
SLOW_COMMANDS = frozenset({CommandName.START_MAPPING, CommandName.STOP_MAPPING, CommandName.SELF_TEST})


class FleetLink:
    def __init__(self, settings: Settings, registry: Registry, store: Store, post: PostFn) -> None:
        self.settings = settings
        self.registry = registry
        self.store = store
        self.post = post
        self.session: Any = None
        self._handles: list[Any] = []
        self._stop = threading.Event()
        self._hb_thread: threading.Thread | None = None
        self.instance_id = (
            uuid.uuid4().hex
        )  # in every PC heartbeat: AGVs see a restarted backend as a new instance
        self.apps: Callable[[], int] = lambda: 0  # open apps (auto mapping needs somebody watching)

    # ------------------------------------------------------------ lifecycle

    def start(self) -> None:
        s = self.settings
        self.session = open_session(
            ZenohSettings(
                mode=s.zenoh_mode,
                listen=s.zenoh_listen,
                connect=s.zenoh_connect,
                multicast_scouting=s.zenoh_multicast_scouting,
            )
        )
        for topic in SUBSCRIBED_TOPICS:
            self._handles.append(self.session.declare_subscriber(keys.agv_wildcard(topic), self._on_sample))
        self._handles.append(
            self.session.liveliness().declare_subscriber(
                keys.agv_wildcard(Topic.ALIVE), self._on_liveliness, history=True
            )
        )
        self._stop.clear()
        self._hb_thread = threading.Thread(target=self._heartbeat, name="fcs-pc-heartbeat", daemon=True)
        self._hb_thread.start()
        log.info(
            "fleet link up (mode=%s connect=%s listen=%s)", s.zenoh_mode, s.zenoh_connect, s.zenoh_listen
        )

    def stop(self) -> None:
        self._stop.set()
        if self._hb_thread is not None:
            self._hb_thread.join(timeout=2.0)
        for h in self._handles:
            try:
                h.undeclare()
            except Exception:  # session may already be closing
                log.debug("undeclare failed", exc_info=True)
        self._handles.clear()
        if self.session is not None:
            self.session.close()
            self.session = None

    def _heartbeat(self) -> None:
        period = 1.0 / self.settings.pc_heartbeat_hz
        while not self._stop.wait(period):
            try:
                self.session.put(
                    keys.PC_HEARTBEAT,
                    encode(
                        PcHeartbeat(
                            backend_version=BACKEND_VERSION, instance_id=self.instance_id, apps=self.apps()
                        )
                    ),
                )
            except Exception:
                log.debug("heartbeat put failed", exc_info=True)

    # ------------------------------------------------------------ inbound

    def _on_liveliness(self, sample: Any) -> None:
        import zenoh

        try:
            agv_id = keys.parse_agv_key(str(sample.key_expr)).agv_id
        except ValueError:
            return
        self.registry.set_alive(agv_id, sample.kind == zenoh.SampleKind.PUT)

    def _on_sample(self, sample: Any) -> None:
        key = str(sample.key_expr)
        try:
            msg = decode_for_key(key, sample.payload.to_bytes())
        except (DecodeError, ValueError) as exc:
            log.warning("dropping bad message on %s: %s", key, exc)
            return
        try:
            self._dispatch(msg)
        except Exception:
            log.exception("handling %s failed", key)

    def _dispatch(self, msg: Any) -> None:
        if isinstance(msg, AgvStatus):
            self.registry.update_status(msg)
        elif isinstance(msg, AgvInfo):
            if self.registry.update_info(msg):
                self.store.record_agv(msg)
        elif isinstance(msg, AlarmMsg):
            if not msg.suggested_fix and (info := lookup(msg.code)) is not None:
                msg = msg.model_copy(update={"suggested_fix": info.fix_text})  # fill from the fault library
            self.registry.update_alarm(msg)
            self.store.record_alarm(msg)
            self.post({"type": "alarm", "alarm": msg.model_dump(mode="json")})
        elif isinstance(msg, EventMsg):
            self.store.record_event(msg)
            self.post({"type": "event", "event": msg.model_dump(mode="json")})
        elif isinstance(msg, DetectionsMsg):
            self.registry.update_stream(msg.agv_id, f"detections:{msg.camera}", msg)
        elif isinstance(msg, PathMsg | ScanMsg | LiveMapMsg | SonarMsg | HealthReport):
            self.registry.update_stream(msg.agv_id, msg.TOPIC, msg)

    # ------------------------------------------------------------ outbound

    def _query(self, key: str, payload: bytes, timeout_s: float) -> list[bytes]:
        if self.session is None:
            return []
        out = []
        for reply in self.session.get(key, payload=payload, timeout=timeout_s):
            if reply.ok is not None:
                out.append(reply.ok.payload.to_bytes())
        return out

    def command(self, agv_id: int, req: CommandRequest) -> CommandReply | None:
        """Blocking request/reply; None if the AGV did not answer in time (command_timeout_s, or
        config_timeout_s for commands that do slow work on the AGV, see SLOW_COMMANDS)."""
        slow = req.command in SLOW_COMMANDS
        timeout_s = self.settings.config_timeout_s if slow else self.settings.command_timeout_s
        for raw in self._query(keys.agv_key(agv_id, Topic.CMD), encode(req), timeout_s):
            try:
                reply = decode(raw, CommandReply)
            except DecodeError as exc:
                log.warning("bad command reply from AGV %d: %s", agv_id, exc)
                continue
            if reply.request_id == req.request_id:
                return reply
        return None

    def logs(self, agv_id: int, req: LogQuery) -> list[LogRecord] | None:
        """Log records from the AGV (it may answer with several chunks); None if it did not answer."""
        raws = self._query(keys.agv_key(agv_id, Topic.LOGS), encode(req), self.settings.config_timeout_s)
        if not raws:
            return None
        records: list[LogRecord] = []
        for raw in raws:
            try:
                chunk = decode(raw, LogChunk)
            except DecodeError as exc:
                log.warning("bad log chunk from AGV %d: %s", agv_id, exc)
                continue
            if chunk.request_id == req.request_id:
                records.extend(chunk.records)
        records.sort(key=lambda r: r.stamp)
        return records

    def journal(self, agv_id: int, req: JournalQuery) -> JournalChunk | None:
        """One chunk of the AGV's journal after `req.after_seq`; None if it did not answer (or has no
        journal)."""
        for raw in self._query(
            keys.agv_key(agv_id, Topic.JOURNAL), encode(req), self.settings.config_timeout_s
        ):
            try:
                chunk = decode(raw, JournalChunk)
            except DecodeError as exc:
                log.warning("bad journal chunk from AGV %d: %s", agv_id, exc)
                continue
            if chunk.request_id == req.request_id and chunk.agv_id == agv_id:
                return chunk
        return None

    def config(self, agv_id: int, req: ConfigRequest) -> ConfigReply | None:
        for raw in self._query(
            keys.agv_key(agv_id, Topic.CONFIG), encode(req), self.settings.config_timeout_s
        ):
            try:
                reply = decode(raw, ConfigReply)
            except DecodeError:
                continue
            if reply.request_id == req.request_id:
                return reply
        return None

    def video(self, agv_id: int, req: VideoRequest) -> VideoReply | None:
        """Start / keep alive / stop a camera stream on the AGV (command timeout: the AGV answers at once)."""
        for raw in self._query(
            keys.agv_key(agv_id, Topic.VIDEO), encode(req), self.settings.command_timeout_s
        ):
            try:
                reply = decode(raw, VideoReply)
            except DecodeError:
                continue
            if reply.request_id == req.request_id:
                return reply
        return None

    def teleop(self, agv_id: int, msg: TeleopMsg) -> None:
        if self.session is not None:
            self.session.put(keys.agv_key(agv_id, Topic.TELEOP), encode(msg))

    def stop_all(self, msg: StopAllMsg) -> None:
        """Fleet-wide soft E-stop broadcast, repeated for robustness (fleet_api.md §2)."""
        payload = encode(msg)
        for i in range(STOP_ALL_REPEATS):
            if self.session is None:
                return
            self.session.put(keys.STOP_ALL, payload)
            if i < STOP_ALL_REPEATS - 1:
                self._stop.wait(STOP_ALL_INTERVAL_S)
