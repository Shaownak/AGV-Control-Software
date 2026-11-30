from pathlib import Path

import pytest

from fleet_api import decode, encode
from fleet_api.journal import Journal, JournalParams, TrackRecorder
from fleet_api.models import (
    AgvState,
    JournalChunk,
    JournalEvent,
    JournalKind,
    JournalQuery,
    LogLevel,
    LogRecord,
    TrackSample,
)

SMALL = JournalParams(segment_bytes=10_000, max_bytes=40_000, cache_records=50)


def fill(j: Journal, n: int, t0: float = 1000.0) -> None:
    for i in range(n):
        if i % 3 == 0:
            j.append(t0 + i, event=JournalEvent(kind="state", message=f"e{i}", data={"i": i}))
        elif i % 3 == 1:
            j.append(
                t0 + i, log=LogRecord(stamp=t0 + i, level=LogLevel.INFO, source="agent", message=f"l{i}")
            )
        else:
            j.append(t0 + i, track=TrackSample(x=i, y=-i, state=AgvState.RUNNING_MISSION, speed_m_s=0.4))


def test_append_read_and_kinds(tmp_path: Path) -> None:
    j = Journal(tmp_path / "j")
    fill(j, 10)
    recs, more = j.read(0, 100)
    assert [r.seq for r in recs] == list(range(1, 11)) and not more
    assert recs[0].event is not None and recs[0].event.message == "e0"
    recs, more = j.read(4, 3)
    assert [r.seq for r in recs] == [5, 6, 7] and more
    tracks, _ = j.read(0, 100, [JournalKind.TRACK])
    assert all(r.kind is JournalKind.TRACK and r.track is not None for r in tracks) and len(tracks) == 3
    with pytest.raises(ValueError):
        j.append(1.0)


def test_survives_restart_and_torn_line(tmp_path: Path) -> None:
    j = Journal(tmp_path / "j")
    fill(j, 7)
    jid = j.journal_id
    seg = sorted((tmp_path / "j").glob("seg_*.jsonl"))[-1]
    with seg.open("a", encoding="utf-8") as f:
        f.write('{"seq": 8, "stamp": 1')  # power cut while writing
    j2 = Journal(tmp_path / "j")
    assert j2.journal_id == jid and j2.last_seq == 7
    assert j2.append(2000.0, event=JournalEvent(kind="state", message="after reboot")) == 8
    recs, _ = Journal(tmp_path / "j").read(6, 10)
    assert [r.seq for r in recs] == [7, 8] and recs[1].event is not None


def test_rotation_pruning_and_reads_from_disk(tmp_path: Path) -> None:
    j = Journal(tmp_path / "j", SMALL)
    fill(j, 600)
    segs = sorted((tmp_path / "j").glob("seg_*.jsonl"))
    assert len(segs) >= 2
    assert sum(s.stat().st_size for s in segs) <= SMALL.max_bytes
    first = j.first_seq
    assert first > 1  # oldest records were rotated out
    recs, more = j.read(
        0, 5
    )  # before the oldest kept record: starts at the oldest (gap visible via first_seq)
    assert recs[0].seq == first and more
    recs, _ = j.read(first + 10, 1000)  # older than the memory cache: read from the files
    assert [r.seq for r in recs] == list(range(first + 11, 601))
    j2 = Journal(tmp_path / "j", SMALL)  # restart: continues after the last record
    assert j2.last_seq == 600 and j2.first_seq == first


def test_lost_meta_starts_a_new_journal(tmp_path: Path) -> None:
    j = Journal(tmp_path / "j")
    fill(j, 3)
    (tmp_path / "j" / "meta.json").unlink()
    j2 = Journal(tmp_path / "j")
    assert j2.journal_id != j.journal_id and j2.last_seq == 0 and j2.read(0, 10) == ([], False)


def test_track_recorder() -> None:
    r = TrackRecorder(moving_s=1.0, idle_s=10.0)
    assert r.due(0.0, AgvState.IDLE, 0.0)
    assert not r.due(5.0, AgvState.IDLE, 0.0)
    assert r.due(5.1, AgvState.RUNNING_MISSION, 0.0)  # state change
    assert not r.due(5.5, AgvState.RUNNING_MISSION, 0.3)
    assert r.due(6.2, AgvState.RUNNING_MISSION, 0.3)  # moving: 1 s
    assert r.due(16.3, AgvState.RUNNING_MISSION, 0.0)  # idle: 10 s
    with pytest.raises(ValueError):
        TrackRecorder(moving_s=0.0)
    with pytest.raises(ValueError):
        JournalParams(segment_bytes=10)


def test_journal_messages_round_trip(tmp_path: Path) -> None:
    j = Journal(tmp_path / "j")
    fill(j, 4)
    recs, more = j.read(0, 10)
    chunk = JournalChunk(
        agv_id=3, request_id="r", journal_id=j.journal_id, first_seq=1, last_seq=4, records=recs, more=more
    )
    back = decode(encode(chunk), JournalChunk)
    assert back == chunk
    q = decode(encode(JournalQuery(after_seq=2, kinds=[JournalKind.LOG])), JournalQuery)
    assert q.after_seq == 2 and q.kinds == [JournalKind.LOG]
