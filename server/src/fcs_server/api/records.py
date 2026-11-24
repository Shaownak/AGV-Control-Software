"""Alarms and audit log."""

from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select

from ..db import AlarmRecord, AuditEntry, EventRecord
from .deps import StateDep, UserDep

router = APIRouter()

MAX_ROWS = 1000


class AlarmOut(BaseModel):
    id: int
    agv_id: int
    code: str
    severity: str
    message: str
    suggested_fix: str
    raised_at: float
    cleared_at: float | None
    active: bool
    acked_by: str | None
    acked_at: float | None


class AuditOut(BaseModel):
    id: int
    ts: float
    user: str
    role: str
    agv_id: int | None
    action: str
    params: dict[str, object]
    ok: bool
    message: str


class EventOut(BaseModel):
    id: int
    ts: float
    agv_id: int
    kind: str
    message: str
    user: str
    data: dict[str, object]


def _alarm(a: AlarmRecord) -> AlarmOut:
    return AlarmOut(
        id=a.id,
        agv_id=a.agv_id,
        code=a.code,
        severity=a.severity,
        message=a.message,
        suggested_fix=a.suggested_fix,
        raised_at=a.raised_at,
        cleared_at=a.cleared_at,
        active=a.active,
        acked_by=a.acked_by,
        acked_at=a.acked_at,
    )


@router.get("/alarms", response_model=list[AlarmOut])
def list_alarms(
    _: UserDep,
    st: StateDep,
    active: bool | None = None,
    agv_id: int | None = None,
    unacked: bool = False,
    limit: int = Query(200, ge=1, le=MAX_ROWS),
) -> list[AlarmOut]:
    q = select(AlarmRecord).order_by(AlarmRecord.raised_at.desc()).limit(limit)
    if active is not None:
        q = q.where(AlarmRecord.active.is_(active))
    if agv_id is not None:
        q = q.where(AlarmRecord.agv_id == agv_id)
    if unacked:
        q = q.where(AlarmRecord.acked_by.is_(None))
    with st.db.session() as s:
        return [_alarm(a) for a in s.scalars(q)]


@router.post("/alarms/{alarm_id}/ack", response_model=AlarmOut)
def ack_alarm(alarm_id: int, p: UserDep, st: StateDep) -> AlarmOut:
    with st.db.session() as s:
        a = s.get(AlarmRecord, alarm_id)
        if a is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such alarm")
        if a.acked_by is None:
            a.acked_by, a.acked_at = p.username, time.time()
        out = _alarm(a)
    st.store.audit(
        p.username, p.role.value, "ack_alarm", out.agv_id, {"alarm_id": alarm_id, "code": out.code}
    )
    st.hub.post({"type": "alarm_ack", "alarm": out.model_dump()})
    return out


@router.get("/audit", response_model=list[AuditOut])
def list_audit(
    _: UserDep,
    st: StateDep,
    since: float | None = None,
    user: str | None = None,
    agv_id: int | None = None,
    action: str | None = None,
    limit: int = Query(200, ge=1, le=MAX_ROWS),
) -> list[AuditOut]:
    q = select(AuditEntry).order_by(AuditEntry.ts.desc(), AuditEntry.id.desc()).limit(limit)
    if since is not None:
        q = q.where(AuditEntry.ts >= since)
    if user is not None:
        q = q.where(AuditEntry.user == user)
    if agv_id is not None:
        q = q.where(AuditEntry.agv_id == agv_id)
    if action is not None:
        q = q.where(AuditEntry.action == action)
    with st.db.session() as s:
        return [
            AuditOut(
                id=e.id,
                ts=e.ts,
                user=e.user,
                role=e.role,
                agv_id=e.agv_id,
                action=e.action,
                params=e.params,
                ok=e.ok,
                message=e.message,
            )
            for e in s.scalars(q)
        ]


@router.get("/events", response_model=list[EventOut])
def list_events(
    _: UserDep,
    st: StateDep,
    since: float | None = None,
    agv_id: int | None = None,
    kind: str | None = None,
    limit: int = Query(200, ge=1, le=MAX_ROWS),
) -> list[EventOut]:
    q = select(EventRecord).order_by(EventRecord.ts.desc(), EventRecord.id.desc()).limit(limit)
    if since is not None:
        q = q.where(EventRecord.ts >= since)
    if agv_id is not None:
        q = q.where(EventRecord.agv_id == agv_id)
    if kind is not None:
        q = q.where(EventRecord.kind == kind)
    with st.db.session() as s:
        return [
            EventOut(
                id=e.id, ts=e.ts, agv_id=e.agv_id, kind=e.kind, message=e.message, user=e.user, data=e.data
            )
            for e in s.scalars(q)
        ]
