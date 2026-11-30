"""Diagnostics v1 (P2.4): fault-code library, per-AGV health, AGV log viewer and export."""

from __future__ import annotations

import time
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Query, Response, status
from fleet_api.faults import FAULTS, FaultInfo, decode_fault_bits, lookup
from fleet_api.models import AlarmMsg, HealthReport, LogLevel, LogQuery, LogRecord
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..db import AgvLog
from ..state import AppState
from .deps import StateDep, UserDep

router = APIRouter()

DEFAULT_LOG_WINDOW_S = 3600.0
MAX_LOG_RECORDS = 10_000
DEFAULT_LOG_RECORDS = 2000


class FaultView(BaseModel):
    """An active fault (from an alarm or an Arduino fault bit) with its library entry, if any."""

    code: str
    source: str  # "alarm" | "arduino"
    message: str
    info: FaultInfo | None


class DiagnosticsOut(BaseModel):
    agv_id: int
    online: bool
    health: HealthReport | None
    health_age_s: float | None
    fault_bits: int
    faults: list[FaultView]
    alarms: list[AlarmMsg]


@router.get("/faults", response_model=list[FaultInfo])
def fault_library(_: UserDep) -> list[FaultInfo]:
    return list(FAULTS)


@router.get("/agvs/{agv_id}/diagnostics", response_model=DiagnosticsOut)
def agv_diagnostics(agv_id: int, _: UserDep, st: StateDep) -> DiagnosticsOut:
    if not st.registry.exists(agv_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"AGV {agv_id} unknown")
    health, age = st.registry.stream(agv_id, "health")
    agv_status, alarms = st.registry.status_and_alarms(agv_id)
    bits = agv_status.fault_bits if agv_status else 0
    faults: list[FaultView] = []
    seen: set[str] = set()
    for a in sorted(alarms, key=lambda a: a.stamp):
        seen.add(a.code)
        faults.append(FaultView(code=a.code, source="alarm", message=a.message, info=lookup(a.code)))
    for code in decode_fault_bits(bits):
        if code not in seen:
            info = lookup(code)
            faults.append(
                FaultView(code=code, source="arduino", message=info.title if info else code, info=info)
            )
    return DiagnosticsOut(
        agv_id=agv_id,
        online=st.registry.is_online(agv_id),
        health=health if isinstance(health, HealthReport) else None,
        health_age_s=age,
        fault_bits=bits,
        faults=faults,
        alarms=alarms,
    )


def _fetch_logs(
    st: AppState, agv_id: int, since: float | None, until: float | None, min_level: LogLevel, limit: int
) -> list[LogRecord]:
    if not st.registry.exists(agv_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"AGV {agv_id} unknown")
    start = since if since is not None else time.time() - DEFAULT_LOG_WINDOW_S
    cursor = st.sync.status().get(agv_id)
    if cursor is not None and cursor.journal_id:
        # Uploaded from the AGV journal (P4.2): also covers the time the PC was off and works while the AGV is
        # offline. The journal holds records >= the agent's journal_min_level (info by default).
        levels = [lv.value for lv in LogLevel]
        wanted = levels[levels.index(min_level.value) :]
        with st.db.session() as s:
            q = select(AgvLog).where(AgvLog.agv_id == agv_id, AgvLog.ts >= start, AgvLog.level.in_(wanted))
            if until is not None:
                q = q.where(AgvLog.ts <= until)
            rows = s.scalars(q.order_by(AgvLog.ts).limit(limit))
            return [
                LogRecord(stamp=r.ts, level=LogLevel(r.level), source=r.source, message=r.message)
                for r in rows
            ]
    records = st.fleet.logs(
        agv_id, LogQuery(since=start, until=until, min_level=min_level, max_records=limit)
    )
    if records is None:
        raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT, f"AGV {agv_id} did not answer the log query")
    return records


class LogsOut(BaseModel):
    agv_id: int
    since: float
    records: list[LogRecord] = Field(default_factory=list)
    truncated: bool


@router.get("/logs/{agv_id}", response_model=LogsOut)
def agv_logs(
    agv_id: int,
    _: UserDep,
    st: StateDep,
    since: float | None = Query(None, description="Unix seconds; default: last hour"),
    until: float | None = None,
    min_level: LogLevel = LogLevel.INFO,
    limit: int = Query(DEFAULT_LOG_RECORDS, ge=1, le=MAX_LOG_RECORDS),
) -> LogsOut:
    records = _fetch_logs(st, agv_id, since, until, min_level, limit)
    start = since if since is not None else time.time() - DEFAULT_LOG_WINDOW_S
    return LogsOut(agv_id=agv_id, since=start, records=records, truncated=len(records) >= limit)


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@router.get(
    "/logs/{agv_id}/export", response_class=Response, responses={200: {"content": {"text/plain": {}}}}
)
def export_agv_logs(
    agv_id: int,
    p: UserDep,
    st: StateDep,
    since: float | None = None,
    until: float | None = None,
    min_level: LogLevel = LogLevel.DEBUG,
    limit: int = Query(MAX_LOG_RECORDS, ge=1, le=MAX_LOG_RECORDS),
) -> Response:
    """Plain-text log file (one record per line, UTC timestamps) for support and troubleshooting."""
    records = _fetch_logs(st, agv_id, since, until, min_level, limit)
    lines = [
        f"# FCS log export AGV {agv_id}, {len(records)} records, exported {_iso(time.time())} by {p.username}"
    ]
    lines += [f"{_iso(r.stamp)} {r.level.value.upper():8s} {r.source}: {r.message}" for r in records]
    st.store.audit(
        p.username,
        p.role.value,
        "export_logs",
        agv_id,
        {"records": len(records), "min_level": min_level.value},
    )
    name = f"agv_{agv_id:02d}_logs_{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.log"
    return Response(
        "\n".join(lines) + "\n",
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
