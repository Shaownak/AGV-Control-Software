"""Tuning and calibration (P3.6, docs/tuning.md): versioned AGV parameter sets, publish, rollback, and the
calibration wizard pass-through.

The PC keeps every version of every AGV's parameter set (table doc_versions, kind `params`, doc id
`agv_<id>`). Saving makes a new version and publishes it to the AGV (config kind `params`, doc `tuning`).
Rollback publishes an older version's values again as a new version, so the history only grows and the AGV's
version always increases. Viewing needs any role; changing parameters and calibrating need engineer.
"""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, HTTPException, status
from fleet_api.models import CommandName, CommandReply, CommandRequest, ConfigKind, ConfigOp, ConfigRequest
from fleet_api.params import PARAM_SPECS, TUNING_DOC_ID, ParamSet, changed, check_values
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..db import DocVersion
from ..documents import PublishResult, VersionConflictError, publish
from ..security import Principal
from ..state import AppState
from .agvs import run_command
from .deps import EngineerDep, StateDep, UserDep

router = APIRouter()

PARAMS_KIND = "params"
QUIET_CALIBRATION_ACTIONS = frozenset({"status"})  # read-only polls: not written to the audit log


def _doc_id(agv_id: int) -> str:
    return f"agv_{agv_id:02d}"


class ParamSpecOut(BaseModel):
    name: str
    group: str
    unit: str
    default: float
    min: float
    max: float
    target: str
    live: bool
    description: str
    hardware_todo: bool


class ParamVersionInfo(BaseModel):
    version: int
    created_at: float
    created_by: str
    note: str
    based_on: int
    changed: list[str]  # parameters that differ from the previous version


class ParamsOut(BaseModel):
    agv_id: int
    params: dict[str, Any] | None  # latest ParamSet on the PC (None = never saved: catalog defaults)
    agv_version: int | None = None  # version stored on the AGV (None = AGV did not answer)
    results: dict[int, PublishResult] = Field(default_factory=dict)
    live: list[str] = Field(default_factory=list)  # changed parameters applied at once
    restart: list[str] = Field(default_factory=list)  # changed parameters that apply after the AGV restarts


class ParamsBody(BaseModel):
    values: dict[str, float]
    note: str = Field(default="", max_length=200)
    base_version: int | None = Field(default=None, ge=0)  # optimistic concurrency: the version edited


class RollbackBody(BaseModel):
    version: int = Field(ge=1)
    note: str = Field(default="", max_length=200)


class CalibrationBody(BaseModel):
    action: str = Field(pattern=r"^(start|input|next|cancel|status)$")
    session_id: str = Field(min_length=1, max_length=64)
    procedure: str = Field(default="", max_length=32)
    inputs: dict[str, float] = Field(default_factory=dict)


# ------------------------------------------------------------------ storage


def _rows(st: AppState, agv_id: int) -> list[DocVersion]:
    with st.db.session() as s:
        return list(
            s.scalars(
                select(DocVersion)
                .where(DocVersion.kind == PARAMS_KIND, DocVersion.doc_id == _doc_id(agv_id))
                .order_by(DocVersion.version)
            )
        )


def _latest(st: AppState, agv_id: int, version: int | None = None) -> ParamSet | None:
    with st.db.session() as s:
        q = select(DocVersion).where(DocVersion.kind == PARAMS_KIND, DocVersion.doc_id == _doc_id(agv_id))
        q = q.where(DocVersion.version == version) if version else q.order_by(DocVersion.version.desc())
        r = s.scalars(q.limit(1)).first()
        return None if r is None else ParamSet.model_validate(r.doc)


def _save(
    st: AppState, agv_id: int, values: dict[str, float], note: str, user: str, base: int | None, based_on: int
) -> ParamSet:
    with st.db.session() as s:
        latest = (
            s.scalar(
                select(func.max(DocVersion.version)).where(
                    DocVersion.kind == PARAMS_KIND, DocVersion.doc_id == _doc_id(agv_id)
                )
            )
            or 0
        )
        if base is not None and base != latest:
            raise VersionConflictError(latest)
        ps = ParamSet(params_version=latest + 1, values=values, note=note, based_on=based_on)
        s.add(
            DocVersion(
                kind=PARAMS_KIND,
                doc_id=_doc_id(agv_id),
                version=ps.params_version,
                ref_id="",
                doc=ps.to_doc(),
                checksum="",
                created_at=time.time(),
                created_by=user,
            )
        )
    return ps


def _agv_version(st: AppState, p: Principal, agv_id: int) -> int | None:
    if not st.registry.is_online(agv_id):
        return None
    reply = st.fleet.config(
        agv_id, ConfigRequest(op=ConfigOp.LIST, kind=ConfigKind.PARAMS, user=p.username, role=p.role)
    )
    if reply is None or not reply.ok:
        return None
    return next((i.version for i in reply.items if i.doc_id == TUNING_DOC_ID), 0)


def _store_and_publish(
    st: AppState,
    p: Principal,
    agv_id: int,
    values: dict[str, float],
    note: str,
    base: int | None,
    based_on: int,
) -> ParamsOut:
    if not st.registry.exists(agv_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"AGV {agv_id} unknown")
    errors = check_values(values)
    if errors:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "; ".join(errors))
    prev = _latest(st, agv_id)
    try:
        ps = _save(st, agv_id, values, note, p.username, base, based_on)
    except VersionConflictError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"parameters changed meanwhile (latest version {exc.latest})"
        ) from exc
    diff = changed(prev.values if prev else {}, ps.values)
    specs = {s.name: s for s in PARAM_SPECS}
    results = publish(
        st.fleet, st.db, p, ConfigKind.PARAMS, TUNING_DOC_ID, ps.params_version, ps.to_doc(), [agv_id]
    )
    action = "rollback_params" if based_on else "set_params"
    st.store.audit(
        p.username,
        p.role.value,
        action,
        agv_id,
        {"version": ps.params_version, "based_on": based_on, "changed": diff, "note": note},
    )
    r = results.get(agv_id)
    st.store.audit(
        p.username,
        p.role.value,
        "publish_params",
        agv_id,
        {"doc_id": TUNING_DOC_ID, "version": ps.params_version},
        ok=bool(r and r.ok),
        message=r.message if r else "",
    )
    return ParamsOut(
        agv_id=agv_id,
        params=ps.to_doc(),
        agv_version=ps.params_version if r and r.ok else None,
        results=results,
        live=[n for n in diff if specs[n].live],
        restart=[n for n in diff if not specs[n].live],
    )


# ------------------------------------------------------------------ endpoints


@router.get("/params/catalog", response_model=list[ParamSpecOut])
def catalog(_: UserDep) -> list[ParamSpecOut]:
    return [
        ParamSpecOut(
            name=s.name,
            group=s.group,
            unit=s.unit,
            default=s.default,
            min=s.min,
            max=s.max,
            target=s.target.value,
            live=s.live,
            description=s.description,
            hardware_todo=s.hardware_todo,
        )
        for s in PARAM_SPECS
    ]


@router.get("/agvs/{agv_id}/params", response_model=ParamsOut)
def get_params(agv_id: int, p: UserDep, st: StateDep, version: int | None = None) -> ParamsOut:
    ps = _latest(st, agv_id, version)
    if version is not None and ps is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no parameter version {version} for AGV {agv_id}")
    return ParamsOut(
        agv_id=agv_id, params=ps.to_doc() if ps else None, agv_version=_agv_version(st, p, agv_id)
    )


@router.get("/agvs/{agv_id}/params/versions", response_model=list[ParamVersionInfo])
def param_versions(agv_id: int, _: UserDep, st: StateDep) -> list[ParamVersionInfo]:
    out: list[ParamVersionInfo] = []
    prev: dict[str, float] = {}
    for r in _rows(st, agv_id):
        ps = ParamSet.model_validate(r.doc)
        out.append(
            ParamVersionInfo(
                version=r.version,
                created_at=r.created_at,
                created_by=r.created_by,
                note=ps.note,
                based_on=ps.based_on,
                changed=changed(prev, ps.values),
            )
        )
        prev = ps.values
    return out


@router.put("/agvs/{agv_id}/params", response_model=ParamsOut)
def put_params(agv_id: int, body: ParamsBody, p: EngineerDep, st: StateDep) -> ParamsOut:
    """Save the values as a new version and publish it to the AGV (live parameters apply at once)."""
    return _store_and_publish(st, p, agv_id, body.values, body.note, body.base_version, 0)


@router.post("/agvs/{agv_id}/params/rollback", response_model=ParamsOut)
def rollback_params(agv_id: int, body: RollbackBody, p: EngineerDep, st: StateDep) -> ParamsOut:
    """Publish an older version's values again, as a new version that records where it came from."""
    old = _latest(st, agv_id, body.version)
    if old is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"no parameter version {body.version} for AGV {agv_id}"
        )
    note = body.note or f"rollback to v{body.version}"
    return _store_and_publish(st, p, agv_id, old.values, note, None, body.version)


@router.post("/agvs/{agv_id}/calibration", response_model=CommandReply)
def calibration(agv_id: int, body: CalibrationBody, p: EngineerDep, st: StateDep) -> CommandReply:
    """Drive a calibration wizard on the AGV (needs the control lock's session). Status polls are not audited;
    every other action is."""
    params: dict[str, Any] = body.model_dump()
    if body.action in QUIET_CALIBRATION_ACTIONS:
        if not st.registry.exists(agv_id):
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"AGV {agv_id} unknown")
        reply = st.fleet.command(
            agv_id, CommandRequest(command=CommandName.CALIBRATE, params=params, user=p.username, role=p.role)
        )
        if reply is None:
            raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT, f"AGV {agv_id} did not answer")
        return reply
    return run_command(st, p, agv_id, CommandName.CALIBRATE, params)
