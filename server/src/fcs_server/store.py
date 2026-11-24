"""Persistence: a single writer thread for telemetry-driven writes, plus synchronous audit writes."""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from typing import Any

from fleet_api.models import AgvInfo, AlarmMsg, EventMsg
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .db import AgvRecord, AlarmRecord, AuditEntry, Database, EventRecord, User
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
            s.add(
                EventRecord(
                    ts=msg.stamp,
                    agv_id=msg.agv_id,
                    kind=msg.kind,
                    message=msg.message,
                    user=msg.user,
                    data=msg.data,
                )
            )
            if msg.kind == "state":  # AGV state changes go to the audit log too (rule 8)
                s.add(
                    AuditEntry(
                        ts=msg.stamp,
                        user=msg.user or AGV_USER,
                        role="",
                        agv_id=msg.agv_id,
                        action="agv_state",
                        params=msg.data,
                        ok=True,
                        message=msg.message,
                    )
                )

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
