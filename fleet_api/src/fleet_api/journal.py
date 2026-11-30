"""Durable AGV journal: events, logs and a pose/state track, kept on the AGV and uploaded to the PC (P4.2).

The AGV appends every event, every log record (>= a minimum level) and a track sample (pose, state, speed,
battery, mission) to an append-only journal on its own disk, also while no PC is listening. The PC asks for
"records after seq N" (`JournalQuery` on `fcs/agv/<id>/journal`) whenever it is connected, so a reconnect
after the PC was off is just a cursor that is behind: the AGV uploads what the PC missed, without touching the
running mission.

Storage: JSON lines in segment files `seg_<first seq, 12 digits>.jsonl` under one directory, plus `meta.json`
with the journal id (a new random id whenever the directory is created, so the PC notices a wiped journal). A
segment is closed at `segment_bytes`; the oldest segments are deleted beyond `max_bytes`. A torn last line
(power cut while writing) is skipped. The newest `cache_records` records are also kept in memory, so the PC's
regular sync never reads the SD card. Thread-safe: the agent loop appends while the fleet bridge reads.

`TrackRecorder` decides when to take a track sample: every `moving_s` while moving, every `idle_s` otherwise,
and at once on a state change.
"""

from __future__ import annotations

import json
import threading
import uuid
from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from .models import AgvState, JournalEvent, JournalKind, JournalRecord, LogRecord, TrackSample

SEGMENT_PREFIX = "seg_"
SEGMENT_SUFFIX = ".jsonl"
META_FILE = "meta.json"


@dataclass(frozen=True)
class JournalParams:
    segment_bytes: int = 4_000_000  # a segment file is closed at this size
    max_bytes: int = (
        200_000_000  # oldest segments are deleted beyond this total (~15 days of 1 Hz track + logs)
    )
    cache_records: int = 5000  # newest records also kept in memory (regular sync without disk reads)

    def __post_init__(self) -> None:
        if self.segment_bytes < 10_000 or self.max_bytes < 2 * self.segment_bytes or self.cache_records < 1:
            raise ValueError("segment_bytes >= 10 kB, max_bytes >= 2 segments, cache_records >= 1")


def _segment_name(first_seq: int) -> str:
    return f"{SEGMENT_PREFIX}{first_seq:012d}{SEGMENT_SUFFIX}"


def _segment_start(path: Path) -> int:
    return int(path.name[len(SEGMENT_PREFIX) : -len(SEGMENT_SUFFIX)])


def _parse(line: str) -> JournalRecord | None:
    try:
        return JournalRecord.model_validate_json(line)
    except ValueError:
        return None  # torn or corrupt line


class Journal:
    def __init__(self, directory: Path, params: JournalParams | None = None) -> None:
        self.dir = directory
        self.p = params or JournalParams()
        self._lock = threading.Lock()
        self.dir.mkdir(parents=True, exist_ok=True)
        meta = self.dir / META_FILE
        journal_id = ""
        if meta.exists():
            try:
                journal_id = str(json.loads(meta.read_text(encoding="utf-8")).get("journal_id", ""))
            except (ValueError, OSError):
                journal_id = ""
        if not journal_id:
            for old in self._segments():  # segments without a readable id cannot be trusted to continue
                old.unlink()
            journal_id = uuid.uuid4().hex
            meta.write_text(json.dumps({"journal_id": journal_id}), encoding="utf-8")
        self.journal_id = journal_id
        self._cache: deque[JournalRecord] = deque(maxlen=self.p.cache_records)
        self.last_seq = 0
        segs = self._segments()
        if segs:
            for rec in self._read_file(segs[-1]):
                self.last_seq = max(self.last_seq, rec.seq)
                self._cache.append(rec)
            self.last_seq = max(self.last_seq, _segment_start(segs[-1]) - 1)
        self._current: Path | None = segs[-1] if segs else None
        self._current_size = self._current.stat().st_size if self._current else 0
        if self._current is not None and self._current_size and not self._ends_with_newline(self._current):
            with self._current.open("a", encoding="utf-8") as f:
                f.write("\n")  # end a torn line so the next record starts on its own line
            self._current_size += 1

    # ------------------------------------------------------------ files
    def _segments(self) -> list[Path]:
        return sorted(self.dir.glob(f"{SEGMENT_PREFIX}*{SEGMENT_SUFFIX}"), key=_segment_start)

    @staticmethod
    def _ends_with_newline(path: Path) -> bool:
        with path.open("rb") as f:
            f.seek(-1, 2)
            return f.read(1) == b"\n"

    @staticmethod
    def _read_file(path: Path) -> Iterator[JournalRecord]:
        with path.open(encoding="utf-8") as f:
            for line in f:
                if line.strip() and (rec := _parse(line)) is not None:
                    yield rec

    @property
    def first_seq(self) -> int:
        """Oldest stored seq (0 when empty)."""
        with self._lock:
            segs = self._segments()
            if not segs or self.last_seq == 0:
                return 0
            return _segment_start(segs[0])

    # ------------------------------------------------------------ write
    def append(
        self,
        stamp: float,
        *,
        event: JournalEvent | None = None,
        log: LogRecord | None = None,
        track: TrackSample | None = None,
    ) -> int:
        """Append one record (exactly one of event / log / track). Returns its seq."""
        given = [
            (k, v)
            for k, v in ((JournalKind.EVENT, event), (JournalKind.LOG, log), (JournalKind.TRACK, track))
            if v is not None
        ]
        if len(given) != 1:
            raise ValueError("exactly one of event, log, track")
        with self._lock:
            seq = self.last_seq + 1
            rec = JournalRecord(seq=seq, stamp=stamp, kind=given[0][0], event=event, log=log, track=track)
            line = rec.model_dump_json(exclude_none=True) + "\n"
            if self._current is None or self._current_size >= self.p.segment_bytes:
                self._current = self.dir / _segment_name(seq)
                self._current_size = 0
                self._prune()
            with self._current.open("a", encoding="utf-8") as f:
                f.write(line)
            self._current_size += len(line.encode("utf-8"))
            self.last_seq = seq
            self._cache.append(rec)
            return seq

    def _prune(self) -> None:
        segs = self._segments()
        total = sum(s.stat().st_size for s in segs)
        while len(segs) > 1 and total > self.p.max_bytes - self.p.segment_bytes:
            old = segs.pop(0)
            total -= old.stat().st_size
            old.unlink()

    # ------------------------------------------------------------ read
    def read(
        self,
        after_seq: int,
        max_records: int,
        kinds: Iterable[JournalKind] | None = None,
    ) -> tuple[list[JournalRecord], bool]:
        """Records with seq > after_seq (of the given kinds), oldest first, at most `max_records`; and
        whether more records follow. Served from memory when the cache reaches back far enough."""
        wanted = set(kinds) if kinds is not None else set(JournalKind)
        with self._lock:
            cache_first = self._cache[0].seq if self._cache else self.last_seq + 1
            if after_seq + 1 >= cache_first:
                source: Iterable[JournalRecord] = list(self._cache)
            else:
                source = self._iter_files(after_seq)
            out: list[JournalRecord] = []
            more = False
            for rec in source:
                if rec.seq <= after_seq or rec.kind not in wanted:
                    continue
                if len(out) >= max_records:
                    more = True
                    break
                out.append(rec)
            return out, more

    def _iter_files(self, after_seq: int) -> Iterator[JournalRecord]:
        segs = self._segments()
        for i, seg in enumerate(segs):
            nxt = _segment_start(segs[i + 1]) if i + 1 < len(segs) else None
            if nxt is not None and nxt <= after_seq + 1:
                continue  # every record of this segment is <= after_seq
            yield from self._read_file(seg)


class TrackRecorder:
    """When to take a track sample: every `moving_s` while moving, every `idle_s` otherwise, at once on a
    state change."""

    def __init__(self, moving_s: float = 1.0, idle_s: float = 10.0, moving_speed_m_s: float = 0.02) -> None:
        if not (0 < moving_s <= idle_s and moving_speed_m_s > 0):
            raise ValueError("need 0 < moving_s <= idle_s and moving_speed_m_s > 0")
        self.moving_s, self.idle_s, self.moving_speed_m_s = moving_s, idle_s, moving_speed_m_s
        self._last_t = -1e18
        self._last_state: AgvState | None = None

    def due(self, now: float, state: AgvState, speed_m_s: float) -> bool:
        period = self.moving_s if speed_m_s >= self.moving_speed_m_s else self.idle_s
        if state is not self._last_state or now - self._last_t >= period:
            self._last_t, self._last_state = now, state
            return True
        return False
