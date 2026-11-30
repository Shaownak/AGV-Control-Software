"""P4.2 log upload and sync after reconnect, replay: unit tests with an in-process journal, and fake AGVs over Zenoh
that keep recording while the backend is off."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

from fake_agv import demo_site
from fake_agv.fleet import FakeFleet, FleetRates, ScheduledFault, build_fleet
from fake_agv.sim_agv import FaultKind
from fastapi.testclient import TestClient
from fleet_api.journal import Journal
from fleet_api.models import (
    AgvState,
    AgvStatus,
    EventMsg,
    JournalChunk,
    JournalEvent,
    JournalQuery,
    LogLevel,
    LogRecord,
    Pose2D,
    TrackSample,
)
from fleet_api.session import ZenohSettings
from sqlalchemy import func, select

from fcs_server.api.replay import ReplayPoint, thin
from fcs_server.app import create_app
from fcs_server.db import AuditEntry, EventRecord, JournalCursor, TrackPoint
from fcs_server.state import AppState

from .conftest import ADMIN_PASSWORD, login, make_settings

PORT = 17_490


def wait_for(pred: Callable[[], bool], timeout: float = 10.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.1)
    return pred()


class FakeAgvJournal:
    """Answers JournalQuery like the AGV bridge, from a real journal."""

    def __init__(self, agv_id: int, journal: Journal) -> None:
        self.agv_id, self.journal, self.answer = agv_id, journal, True

    def __call__(self, agv_id: int, req: JournalQuery) -> JournalChunk | None:
        if agv_id != self.agv_id or not self.answer:
            return None
        records, more = self.journal.read(req.after_seq, req.max_records, req.kinds)
        return JournalChunk(
            agv_id=agv_id,
            request_id=req.request_id,
            journal_id=self.journal.journal_id,
            first_seq=self.journal.first_seq,
            last_seq=self.journal.last_seq,
            records=records,
            more=more,
        )


def _record(j: Journal, t0: float, n: int) -> None:
    for i in range(n):
        t = t0 + i
        j.append(t, track=TrackSample(x=float(i), y=1.0, state=AgvState.RUNNING_MISSION, speed_m_s=0.5))
        if i % 10 == 0:
            j.append(t, log=LogRecord(stamp=t, level=LogLevel.INFO, source="agent", message=f"step {i}"))
    j.append(t0 + n, event=JournalEvent(kind="state", message="RUNNING_MISSION -> IDLE: done", data={"i": n}))


def test_sync_replay_logs_and_dedupe(offline_client: TestClient, tmp_path: Path) -> None:
    st: AppState = offline_client.app.state.fcs  # type: ignore[attr-defined]
    admin = login(offline_client, "admin", ADMIN_PASSWORD)
    t0 = time.time() - 600
    j = Journal(tmp_path / "agv5")
    _record(j, t0, 120)
    agv = FakeAgvJournal(5, j)
    st.sync.query = agv
    st.sync.s = st.settings.model_copy(update={"journal_chunk_records": 50})
    st.registry.update_status(AgvStatus(agv_id=5, state=AgvState.IDLE, pose=Pose2D()))
    st.registry.tick()
    # The same state change also arrived live while the PC was on: stored once.
    st.store.record_event(
        EventMsg(
            agv_id=5, stamp=t0 + 120, kind="state", message="RUNNING_MISSION -> IDLE: done", data={"i": 120}
        )
    )
    st.sync.round()
    st.store.flush()
    with st.db.session() as s:
        assert s.scalar(select(func.count()).select_from(TrackPoint)) == 120
        assert s.scalar(select(func.count()).select_from(EventRecord).where(EventRecord.kind == "state")) == 1
        assert (
            s.scalar(select(func.count()).select_from(AuditEntry).where(AuditEntry.action == "agv_state"))
            == 1
        )
        cur = s.get(JournalCursor, 5)
        assert cur is not None and cur.last_seq == j.last_seq and cur.journal_id == j.journal_id

    # Nothing new: no duplicates on the next round; new records are picked up after the cursor.
    st.sync.round()
    _record(j, t0 + 200, 5)
    st.sync.round()
    st.store.flush()
    with st.db.session() as s:
        assert s.scalar(select(func.count()).select_from(TrackPoint)) == 125

    r = offline_client.get("/api/v1/replay", headers=admin, params={"since": t0 - 1, "until": t0 + 300})
    assert r.status_code == 200, r.text
    body = r.json()
    (track,) = body["tracks"]
    assert track["agv_id"] == 5 and len(track["points"]) == 125 and track["points"][0]["x"] == 0.0
    assert any(e["message"].startswith("RUNNING_MISSION -> IDLE") for e in body["events"])
    thinned = offline_client.get(
        "/api/v1/replay", headers=admin, params={"since": t0 - 1, "until": t0 + 300, "max_points": 20}
    ).json()["tracks"][0]
    assert thinned["thinned"] and len(thinned["points"]) <= 30
    assert (
        offline_client.get("/api/v1/replay", headers=admin, params={"since": t0, "until": t0 - 1}).status_code
        == 422
    )

    logs = offline_client.get("/api/v1/logs/5", headers=admin, params={"since": t0 - 1})
    assert (
        logs.status_code == 200 and len(logs.json()["records"]) == 13
    )  # served from the upload, AGV not asked

    sync = offline_client.get("/api/v1/journal/sync", headers=admin).json()
    assert sync[0]["agv_id"] == 5 and sync[0]["behind"] == 0 and sync[0]["lost_records"] == 0


def test_journal_restart_and_lost_records(offline_client: TestClient, tmp_path: Path) -> None:
    st: AppState = offline_client.app.state.fcs  # type: ignore[attr-defined]
    st.registry.update_status(AgvStatus(agv_id=6, state=AgvState.IDLE, pose=Pose2D()))
    st.registry.tick()
    j = Journal(tmp_path / "a")
    _record(j, time.time() - 100, 10)
    st.sync.query = FakeAgvJournal(6, j)
    st.sync.round()
    j2 = Journal(tmp_path / "b")  # the AGV's disk was wiped: new journal id, seq from 1
    _record(j2, time.time() - 50, 3)
    st.sync.query = FakeAgvJournal(6, j2)
    st.sync.round()
    st.store.flush()
    cur = st.sync.status()[6]
    assert cur.journal_id == j2.journal_id and cur.last_seq == j2.last_seq
    with st.db.session() as s:
        notes = list(s.scalars(select(EventRecord.message).where(EventRecord.kind == "journal")))
        assert any("restarted" in n for n in notes)
        assert s.scalar(select(func.count()).select_from(TrackPoint).where(TrackPoint.agv_id == 6)) == 13

    # Records rotated out before the PC read them are counted, not silently skipped.
    agv = FakeAgvJournal(6, j2)
    st.sync.cursors[6].last_seq = 0
    real = agv.__call__

    def gap(agv_id: int, req: JournalQuery) -> JournalChunk | None:
        chunk = real(agv_id, req)
        if chunk is None:
            return None
        return chunk.model_copy(update={"first_seq": 3, "records": [r for r in chunk.records if r.seq >= 3]})

    st.sync.query = gap
    st.sync.sync_agv(6)
    assert st.sync.status()[6].lost_records == 2


def test_thin_keeps_state_changes() -> None:
    pts = [
        ReplayPoint(
            t=i,
            x=i,
            y=0,
            theta=0,
            state="IDLE" if i != 501 else "FAULT",
            speed_m_s=0,
            battery_pct=0,
            map_id="",
            mission_id="",
            step=0,
        )
        for i in range(1000)
    ]
    kept, thinned = thin(pts, 100)
    assert thinned and len(kept) < 120 and any(p.state == "FAULT" for p in kept) and kept[-1].t == 999


def test_pc_off_then_on_catches_up_from_fake_agvs(tmp_path: Path) -> None:
    """Fake AGVs run and record while no backend exists (a bumper fault on AGV-02 included); the backend starts,
    uploads what it missed, is stopped, and a restarted backend continues from its stored cursor."""
    graph = demo_site.demo_graph()
    agvs = build_fleet(
        2, graph, [], demo_site.spawn_poses(graph, 2), time.time(), demo_site.ROOM, journal_dir=tmp_path / "j"
    )
    fleet = FakeFleet(
        agvs,
        ZenohSettings(listen=[f"tcp/127.0.0.1:{PORT}"], multicast_scouting=False),
        FleetRates(),
        [ScheduledFault(2, FaultKind.BUMPER, 1.0)],
    )
    fleet.start()
    try:
        time.sleep(3.0)  # the PC is off
        pc_start = time.time()
        settings = make_settings(tmp_path / "pc", zenoh_connect=[f"tcp/127.0.0.1:{PORT}"], journal_sync_s=1.0)
        with TestClient(create_app(settings)) as client:
            admin = login(client, "admin", ADMIN_PASSWORD)
            st: AppState = client.app.state.fcs  # type: ignore[attr-defined]

            def caught_up(after: float) -> bool:
                s = client.get("/api/v1/journal/sync", headers=admin).json()
                return len(s) == 2 and all(
                    x["last_seq"] > 0 and x["behind"] == 0 and x["synced_at"] > after for x in s
                )

            assert wait_for(lambda: caught_up(pc_start), 15.0)
            st.store.flush()
            replay = client.get(
                "/api/v1/replay", headers=admin, params={"since": pc_start - 60, "until": time.time()}
            ).json()
            assert {t["agv_id"] for t in replay["tracks"]} == {1, 2}
            assert all(
                t["points"][0]["t"] < pc_start for t in replay["tracks"]
            )  # recorded while the PC was off
            offline_events = [e for e in replay["events"] if e["ts"] < pc_start]
            assert any(e["agv_id"] == 2 and "FAULT" in e["message"] for e in offline_events)
            with st.db.session() as s:
                audited = s.scalar(
                    select(func.count())
                    .select_from(AuditEntry)
                    .where(AuditEntry.action == "agv_state", AuditEntry.ts < pc_start)
                )
                assert audited and audited >= 2  # state changes made with the PC off reach the audit log
                before = s.scalar(select(func.count()).select_from(TrackPoint))
        # PC off again; the AGVs keep recording (a track sample written straight into AGV-01's journal).
        journal = agvs[0].journal
        assert journal is not None
        journal.append(time.time(), track=TrackSample(x=1.0, y=2.0, state=AgvState.IDLE))
        time.sleep(1.0)
        restart = time.time()
        with TestClient(create_app(settings)) as client:
            admin = login(client, "admin", ADMIN_PASSWORD)
            st = client.app.state.fcs  # type: ignore[attr-defined]
            assert wait_for(lambda: caught_up(restart), 15.0)
            st.store.flush()
            with st.db.session() as s:
                rows = s.execute(select(TrackPoint.agv_id, TrackPoint.ts)).all()
                assert len(rows) > (before or 0)
                assert len(rows) == len(set(rows))  # continued from the cursor: nothing stored twice
    finally:
        fleet.stop()
