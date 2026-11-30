"""Replay of a recorded time window (P4.2) and the state of the AGV journal upload.

Track points come from the AGV journals (recorded on the AGV, also while the PC was off), so a window can be
replayed once the AGVs are back online and synced.
"""

from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..db import EventRecord, TrackPoint
from .deps import StateDep, UserDep

router = APIRouter()

MAX_WINDOW_S = 24 * 3600.0
DEFAULT_MAX_POINTS = 5000  # per AGV; longer windows are thinned (state changes are always kept)
MAX_POINTS = 50_000
MAX_EVENTS = 5000


class ReplayPoint(BaseModel):
    t: float
    x: float
    y: float
    theta: float
    state: str
    speed_m_s: float
    battery_pct: float
    map_id: str
    mission_id: str
    step: int


class ReplayTrack(BaseModel):
    agv_id: int
    name: str
    points: list[ReplayPoint] = Field(default_factory=list)
    thinned: bool = False


class ReplayEvent(BaseModel):
    ts: float
    agv_id: int
    kind: str
    message: str
    user: str


class ReplayOut(BaseModel):
    since: float
    until: float
    tracks: list[ReplayTrack] = Field(default_factory=list)
    events: list[ReplayEvent] = Field(default_factory=list)
    events_truncated: bool = False


def thin(points: list[ReplayPoint], max_points: int) -> tuple[list[ReplayPoint], bool]:
    """Every n-th point so at most ~max_points remain; the first, the last and every state change are kept."""
    if len(points) <= max_points:
        return points, False
    stride = -(-len(points) // max_points)
    out = [
        p
        for i, p in enumerate(points)
        if i % stride == 0 or i == len(points) - 1 or (i > 0 and p.state != points[i - 1].state)
    ]
    return out, True


@router.get("/replay", response_model=ReplayOut)
def replay(
    _: UserDep,
    st: StateDep,
    since: float = Query(..., description="window start, Unix seconds"),
    until: float | None = Query(None, description="window end, Unix seconds (default: now)"),
    agv_id: list[int] | None = Query(None, description="AGVs to include (default: all)"),
    max_points: int = Query(DEFAULT_MAX_POINTS, ge=10, le=MAX_POINTS, description="per AGV"),
) -> ReplayOut:
    """Track points (pose, state, speed, battery, mission) and events of a time window, oldest first."""
    end = until if until is not None else time.time()
    if end <= since:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "until must be after since")
    if end - since > MAX_WINDOW_S:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"window longer than {MAX_WINDOW_S / 3600:.0f} h"
        )
    by_agv: dict[int, list[ReplayPoint]] = {}
    with st.db.session() as s:
        q = select(TrackPoint).where(TrackPoint.ts >= since, TrackPoint.ts <= end)
        if agv_id:
            q = q.where(TrackPoint.agv_id.in_(agv_id))
        for r in s.scalars(q.order_by(TrackPoint.agv_id, TrackPoint.ts)):
            by_agv.setdefault(r.agv_id, []).append(
                ReplayPoint(
                    t=r.ts,
                    x=r.x,
                    y=r.y,
                    theta=r.theta,
                    state=r.state,
                    speed_m_s=r.speed_m_s,
                    battery_pct=r.battery_pct,
                    map_id=r.map_id,
                    mission_id=r.mission_id,
                    step=r.step,
                )
            )
        eq = select(EventRecord).where(EventRecord.ts >= since, EventRecord.ts <= end)
        if agv_id:
            eq = eq.where(EventRecord.agv_id.in_(agv_id))
        rows = list(s.scalars(eq.order_by(EventRecord.ts).limit(MAX_EVENTS + 1)))
    tracks = []
    for aid, pts in sorted(by_agv.items()):
        kept, thinned = thin(pts, max_points)
        tracks.append(ReplayTrack(agv_id=aid, name=_name(st, aid), points=kept, thinned=thinned))
    events = [
        ReplayEvent(ts=e.ts, agv_id=e.agv_id, kind=e.kind, message=e.message, user=e.user)
        for e in rows[:MAX_EVENTS]
    ]
    return ReplayOut(
        since=since, until=end, tracks=tracks, events=events, events_truncated=len(rows) > MAX_EVENTS
    )


def _name(st: StateDep, agv_id: int) -> str:
    view = st.registry.view(agv_id) or {}
    name = view.get("name")
    return str(name) if name else f"AGV-{agv_id:02d}"


class SyncOut(BaseModel):
    agv_id: int
    online: bool
    journal_id: str
    last_seq: int
    newest_seq: int
    behind: int  # records the AGV had that the PC has not read yet (at the last sync)
    synced_at: float
    lost_records: int


@router.get("/journal/sync", response_model=list[SyncOut])
def journal_sync(_: UserDep, st: StateDep) -> list[SyncOut]:
    """How far the PC has read each AGV's journal (log upload and sync after reconnect)."""
    return [
        SyncOut(
            agv_id=aid,
            online=st.registry.is_online(aid),
            journal_id=c.journal_id,
            last_seq=c.last_seq,
            newest_seq=c.newest_seq,
            behind=max(0, c.newest_seq - c.last_seq),
            synced_at=c.synced_at,
            lost_records=c.lost_records,
        )
        for aid, c in sorted(st.sync.status().items())
    ]
