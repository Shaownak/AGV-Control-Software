"""AGV journal upload and sync (P4.2): the PC catches up on everything an AGV recorded, also while the PC was
off.

Every `journal_sync_s` each online AGV is asked for its journal records after the PC's cursor (`JournalQuery`
on `fcs/agv/<id>/journal`), up to `journal_max_chunks` chunks of `journal_chunk_records` per round. Records go
to the database through the store's writer thread together with the new cursor; the cursor is also advanced in
memory at once, so the next query never asks for the same records twice. An AGV that comes back online is
synced at once.

- A new `journal_id` (the AGV's journal was recreated) restarts the cursor at 0 and is noted as an event.
- Records rotated out on the AGV before the PC read them (`first_seq` beyond the cursor) are counted and
  noted.
- Reading the journal is read-only on the AGV and never touches the running mission.

Uploaded track points and AGV logs older than `journal_retention_days` are deleted once a day.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from fleet_api.models import JournalChunk, JournalQuery
from sqlalchemy import select

from .config import Settings
from .db import Database, JournalCursor
from .registry import Registry
from .store import Store

log = logging.getLogger(__name__)

PRUNE_EVERY_S = 24 * 3600.0
ONLINE_CHECK_S = 1.0  # how often newly online AGVs are looked for between rounds
DAY_S = 24 * 3600.0

QueryFn = Callable[[int, JournalQuery], JournalChunk | None]


@dataclass
class Cursor:
    journal_id: str = ""
    last_seq: int = 0
    newest_seq: int = 0
    synced_at: float = 0.0
    lost_records: int = 0


class JournalSync:
    def __init__(
        self,
        settings: Settings,
        registry: Registry,
        store: Store,
        db: Database,
        query: QueryFn,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.s = settings
        self.registry = registry
        self.store = store
        self.db = db
        self.query = query
        self.clock = clock
        self.cursors: dict[int, Cursor] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._online: set[int] = set()
        self._next_prune = 0.0

    # ------------------------------------------------------------ lifecycle
    def load(self) -> None:
        with self.db.session() as s:
            for row in s.scalars(select(JournalCursor)):
                self.cursors[row.agv_id] = Cursor(
                    row.journal_id, row.last_seq, row.newest_seq, row.synced_at, row.lost_records
                )

    def start(self) -> None:
        self.load()
        self._thread = threading.Thread(target=self._run, name="fcs-journal-sync", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=self.s.config_timeout_s + 5.0)
            self._thread = None

    def wake(self) -> None:
        """Sync now (an AGV came online)."""
        self._wake.set()

    def _run(self) -> None:
        next_round = 0.0
        while not self._stop.is_set():
            try:
                now = self.clock()
                if now >= next_round:
                    next_round = now + self.s.journal_sync_s
                    self.round()
                else:  # between rounds: an AGV that just came online is synced at once
                    online = {aid for aid in self.registry.ids() if self.registry.is_online(aid)}
                    for agv_id in sorted(online - self._online):
                        self.sync_agv(agv_id)
                    self._online = online
            except Exception:
                log.exception("journal sync round failed")
            self._wake.wait(min(ONLINE_CHECK_S, self.s.journal_sync_s))
            if self._wake.is_set():
                self._wake.clear()
                next_round = 0.0

    # ------------------------------------------------------------ sync
    def round(self) -> None:
        """One pass over the online AGVs (also called directly by tests)."""
        online = {aid for aid in self.registry.ids() if self.registry.is_online(aid)}
        for agv_id in sorted(online):
            if self._stop.is_set():
                return
            self.sync_agv(agv_id)
        self._online = online
        now = self.clock()
        if now >= self._next_prune:
            self._next_prune = now + PRUNE_EVERY_S
            self.store.prune_journal_data(now - self.s.journal_retention_days * DAY_S)

    def sync_agv(self, agv_id: int) -> int:
        """Pull new records of one AGV; returns how many were stored."""
        stored = 0
        for _ in range(self.s.journal_max_chunks):
            with self._lock:
                cur = self.cursors.setdefault(agv_id, Cursor())
                after = cur.last_seq
            chunk = self.query(
                agv_id, JournalQuery(after_seq=after, max_records=self.s.journal_chunk_records)
            )
            if chunk is None:
                return stored  # not answering (old agent without a journal, or busy): try next round
            with self._lock:
                lost = 0
                if chunk.journal_id != cur.journal_id:
                    if cur.journal_id:
                        self.store.record_journal_note(
                            agv_id,
                            "AGV journal restarted (new journal id): reading it from the start",
                            old=cur.journal_id,
                            new=chunk.journal_id,
                        )
                    restart = cur.journal_id != ""
                    cur.journal_id, cur.last_seq = chunk.journal_id, 0
                    if restart or after != 0:
                        continue  # ask again from seq 0 of the new journal
                if chunk.first_seq > cur.last_seq + 1 and chunk.records:
                    lost = chunk.first_seq - cur.last_seq - 1
                    cur.lost_records += lost
                    self.store.record_journal_note(
                        agv_id,
                        f"{lost} AGV journal records were rotated out before upload",
                        first=cur.last_seq + 1,
                        last=chunk.first_seq - 1,
                    )
                if chunk.records:
                    cur.last_seq = chunk.records[-1].seq
                cur.newest_seq = chunk.last_seq
                cur.synced_at = self.clock()
                snapshot = JournalCursor(
                    agv_id=agv_id,
                    journal_id=cur.journal_id,
                    last_seq=cur.last_seq,
                    newest_seq=cur.newest_seq,
                    synced_at=cur.synced_at,
                )
            self.store.ingest_journal(chunk, snapshot, lost)
            stored += len(chunk.records)
            if not chunk.more:
                break
        return stored

    def status(self) -> dict[int, Cursor]:
        with self._lock:
            return {aid: Cursor(**vars(c)) for aid, c in self.cursors.items()}
