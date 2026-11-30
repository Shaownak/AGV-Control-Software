"""Persistence: a single writer thread for telemetry-driven writes, plus synchronous audit writes."""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from typing import Any

from fleet_api.models import AgvInfo, AlarmMsg, EventMsg, JournalChunk, JournalKind, JournalRecord
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from .db import (
    AgvLog,
    AgvRecord,
    AlarmRecord,
    AuditEntry,
    Database,
    EventRecord,
    JournalCursor,
    TrackPoint,
    User,
)
from .security import generate_password, hash_password

log = logging.getLogger(__name__)

Job = Callable[[Session], None]
SYSTEM_USER = "system"
AGV_USER = "agv"


class Store:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._q: queue.Queue[Job | None] = queue.Queue()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------ writer thread

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="fcs-db-writer", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._thread is not None:
            self._q.put(None)
            self._thread.join(timeout=5.0)
            self._thread = None

    def flush(self) -> None:
        """Block until every queued write is done (tests, shutdown)."""
        self._q.join()

    def submit(self, job: Job) -> None:
        self._q.put(job)

    def _run(self) -> None:
        while True:
            job = self._q.get()
            try:
                if job is None:
                    return
                with self.db.session() as s:
                    job(s)
            except Exception:
                log.exception("database write failed")
            finally:
                self._q.task_done()

    # ------------------------------------------------------------ audit (rule 8)

    def audit(
        self,
        user: str,
        role: str,
        action: str,
        agv_id: int | None = None,
        params: dict[str, Any] | None = None,
        ok: bool = True,
        message: str = "",
        ts: float | None = None,
        sync: bool = True,
    ) -> None:
        entry_kw = {
            "ts": ts if ts is not None else time.time(),
            "user": user,
            "role": role,
            "agv_id": agv_id,
            "action": action,
            "params": params or {},
            "ok": ok,
            "message": message,
        }

        def job(s: Session) -> None:
            s.add(AuditEntry(**entry_kw))

        if sync:
            with self.db.session() as s:
                job(s)
        else:
            self.submit(job)

    # ------------------------------------------------------------ telemetry-driven records

    def record_agv(self, info: AgvInfo) -> None:
        def job(s: Session) -> None:
            rec = s.get(AgvRecord, info.agv_id)
            now = time.time()
            if rec is None:
                s.add(
                    AgvRecord(
                        agv_id=info.agv_id,
                        name=info.name,
                        model=info.model,
                        sw_version=info.sw_version,
                        simulated=info.simulated,
                        first_seen=now,
                        last_seen=now,
                    )
                )
            else:
                rec.name, rec.model, rec.sw_version = info.name, info.model, info.sw_version
                rec.simulated, rec.last_seen = info.simulated, now

        self.submit(job)

    def touch_agvs(self, agv_ids: list[int]) -> None:
        if not agv_ids:
            return
        now = time.time()

        def job(s: Session) -> None:
            s.execute(update(AgvRecord).where(AgvRecord.agv_id.in_(agv_ids)).values(last_seen=now))

        self.submit(job)

    def record_alarm(self, msg: AlarmMsg) -> None:
        def job(s: Session) -> None:
            if s.get(AgvRecord, msg.agv_id) is None:
                s.add(AgvRecord(agv_id=msg.agv_id, first_seen=msg.stamp, last_seen=msg.stamp))
                s.flush()
            open_rec = s.scalars(
                select(AlarmRecord).where(
                    AlarmRecord.agv_id == msg.agv_id,
                    AlarmRecord.code == msg.code,
                    AlarmRecord.active.is_(True),
                )
            ).first()
            if msg.active and open_rec is None:
                s.add(
                    AlarmRecord(
                        agv_id=msg.agv_id,
                        code=msg.code,
                        severity=msg.severity.value,
                        message=msg.message,
                        suggested_fix=msg.suggested_fix,
                        raised_at=msg.stamp,
                        active=True,
                    )
                )
            elif not msg.active and open_rec is not None:
                open_rec.active = False
                open_rec.cleared_at = msg.stamp

        self.submit(job)

    def record_event(self, msg: EventMsg) -> None:
        def job(s: Session) -> None:
            if not _event_known(s, msg.agv_id, msg.stamp, msg.kind, msg.message):  # may have come by journal
                _add_event(s, msg.agv_id, msg.stamp, msg.kind, msg.message, msg.user, msg.data)

        self.submit(job)

    # ------------------------------------------------------------ journal upload (P4.2)

    def ingest_journal(self, chunk: JournalChunk, cursor: JournalCursor, lost: int = 0) -> None:
        """Store one uploaded journal chunk and advance the AGV's cursor in the same transaction. Events
        that also came live (same AGV, stamp, kind and message) are not stored twice; state changes also go
        to the audit log (rule 8), so changes made while the PC was off are audited once it is back."""
        agv_id = chunk.agv_id
        values = {
            "journal_id": cursor.journal_id,
            "last_seq": cursor.last_seq,
            "newest_seq": cursor.newest_seq,
            "synced_at": cursor.synced_at,
        }
        records = list(chunk.records)

        def job(s: Session) -> None:
            for rec in records:
                _ingest_record(s, agv_id, rec)
            row = s.get(JournalCursor, agv_id)
            if row is None:
                row = JournalCursor(agv_id=agv_id, lost_records=0)
                s.add(row)
            for k, v in values.items():
                setattr(row, k, v)
            row.lost_records = (row.lost_records or 0) + lost

        self.submit(job)

    def record_journal_note(self, agv_id: int, message: str, **data: Any) -> None:
        """A sync event (journal restarted, records lost before upload)."""
        now = time.time()
        self.submit(lambda s: _add_event(s, agv_id, now, "journal", message, SYSTEM_USER, data))

    def prune_journal_data(self, older_than: float) -> None:
        def job(s: Session) -> None:
            s.execute(delete(TrackPoint).where(TrackPoint.ts < older_than))
            s.execute(delete(AgvLog).where(AgvLog.ts < older_than))

        self.submit(job)

    def record_link_event(self, agv_id: int, online: bool) -> None:
        now = time.time()

        def job(s: Session) -> None:
            s.add(
                EventRecord(
                    ts=now,
                    agv_id=agv_id,
                    kind="link",
                    message="online" if online else "offline",
                    user=SYSTEM_USER,
                    data={"online": online},
                )
            )

        self.submit(job)

    # ------------------------------------------------------------ users

    def ensure_admin(self, username: str, password: str, password_file: Any) -> str | None:
        """Create the first admin if there are no users. Returns the generated password, if any."""
        with self.db.session() as s:
            if s.scalars(select(User).limit(1)).first() is not None:
                return None
            generated = None
            if not password:
                password = generated = generate_password()
                password_file.write_text(
                    f"Initial FCS admin login\nuser: {username}\npassword: {password}\n"
                    "Change it after the first login, then delete this file.\n",
                    encoding="utf-8",
                )
            s.add(User(username=username, password_hash=hash_password(password), role="admin", active=True))
        log.warning(
            "created initial admin user %r%s",
            username,
            f"; password written to {password_file}" if generated else "",
        )
        return generated


def _event_known(s: Session, agv_id: int, ts: float, kind: str, message: str) -> bool:
    q = select(EventRecord.id).where(
        EventRecord.agv_id == agv_id,
        EventRecord.ts == ts,
        EventRecord.kind == kind,
        EventRecord.message == message,
    )
    return s.scalars(q.limit(1)).first() is not None


def _add_event(
    s: Session, agv_id: int, ts: float, kind: str, message: str, user: str, data: dict[str, Any]
) -> None:
    s.add(EventRecord(ts=ts, agv_id=agv_id, kind=kind, message=message, user=user, data=data))
    if kind == "state":  # AGV state changes go to the audit log too (rule 8)
        s.add(
            AuditEntry(
                ts=ts,
                user=user or AGV_USER,
                role="",
                agv_id=agv_id,
                action="agv_state",
                params=data,
                ok=True,
                message=message,
            )
        )


def _ingest_record(s: Session, agv_id: int, rec: JournalRecord) -> None:
    if rec.kind is JournalKind.EVENT and rec.event is not None:
        e = rec.event
        if not _event_known(s, agv_id, rec.stamp, e.kind, e.message):
            _add_event(s, agv_id, rec.stamp, e.kind, e.message, e.user, e.data)
    elif rec.kind is JournalKind.LOG and rec.log is not None:
        lg = rec.log
        s.add(AgvLog(agv_id=agv_id, ts=lg.stamp, level=lg.level.value, source=lg.source, message=lg.message))
    elif rec.kind is JournalKind.TRACK and rec.track is not None:
        t = rec.track
        s.add(
            TrackPoint(
                agv_id=agv_id,
                ts=rec.stamp,
                x=t.x,
                y=t.y,
                theta=t.theta,
                state=t.state.value,
                speed_m_s=t.speed_m_s,
                battery_pct=t.battery_pct,
                map_id=t.map_id,
                mission_id=t.mission_id,
                step=t.step,
            )
        )
