"""Fleet registry, commands, control lock and STOP ALL (docs/backend_api.md §2)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

from fastapi import APIRouter, HTTPException, status
from fleet_api.models import (
    COMMAND_MIN_ROLE,
    CommandName,
    CommandReply,
    CommandRequest,
    StopAllMsg,
    VideoAction,
    VideoReply,
    VideoRequest,
)
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..control import ControlLock
from ..db import AgvRecord
from ..security import Principal
from ..state import AppState
from .deps import AdminDep, StateDep, UserDep

router = APIRouter()

# Control-lock commands go through /agvs/{id}/control so the backend can track the holder.
LOCK_COMMANDS = {CommandName.ACQUIRE_CONTROL, CommandName.RELEASE_CONTROL}
STOP_ALL_WORKERS = 16


class CommandBody(BaseModel):
    command: CommandName
    params: dict[str, Any] = Field(default_factory=dict)


class AgvPatch(BaseModel):
    display_name: str = Field(max_length=64)


class ControlOut(BaseModel):
    agv_id: int
    session_id: str
    username: str


class StopAllBody(BaseModel):
    reason: str = ""


class StopAllOut(BaseModel):
    broadcast: bool
    results: dict[int, CommandReply | None]


def known_agvs(st: AppState) -> list[dict[str, Any]]:
    """Live registry merged with AGVs remembered in the database but not seen since start-up."""
    views = {v["agv_id"]: v for v in st.registry.snapshot()}
    with st.db.session() as s:
        for rec in s.scalars(select(AgvRecord)):
            v = views.get(rec.agv_id)
            if v is None:
                views[rec.agv_id] = {
                    "agv_id": rec.agv_id,
                    "name": rec.display_name or rec.name,
                    "online": False,
                    "stale": True,
                    "status_age_s": None,
                    "info": None,
                    "status": None,
                    "active_alarms": [],
                    "last_seen": rec.last_seen,
                }
            else:
                v["last_seen"] = rec.last_seen
    return [views[k] for k in sorted(views)]


def run_command(
    st: AppState, p: Principal, agv_id: int, command: CommandName, params: dict[str, Any] | None = None
) -> CommandReply:
    """Role check, forward over the fleet API, audit (always), map failures to HTTP errors."""
    params = params or {}
    required = COMMAND_MIN_ROLE[command]
    if not p.allows(required):
        st.store.audit(
            p.username,
            p.role.value,
            command.value,
            agv_id,
            params,
            ok=False,
            message=f"forbidden: needs {required.value}",
        )
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"{command.value} needs role {required.value}")
    if not st.registry.exists(agv_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"AGV {agv_id} unknown")
    req = CommandRequest(command=command, params=params, user=p.username, role=p.role)
    reply = st.fleet.command(agv_id, req)
    if reply is None:
        st.store.audit(p.username, p.role.value, command.value, agv_id, params, ok=False, message="no reply")
        raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT, f"AGV {agv_id} did not answer")
    st.store.audit(
        p.username, p.role.value, command.value, agv_id, params, ok=reply.ok, message=reply.message
    )
    return reply


@router.get("/agvs")
def list_agvs(_: UserDep, st: StateDep) -> list[dict[str, Any]]:
    return known_agvs(st)


@router.get("/agvs/{agv_id}")
def get_agv(agv_id: int, _: UserDep, st: StateDep) -> dict[str, Any]:
    for v in known_agvs(st):
        if v["agv_id"] == agv_id:
            return v
    raise HTTPException(status.HTTP_404_NOT_FOUND, f"AGV {agv_id} unknown")


@router.patch("/agvs/{agv_id}")
def patch_agv(agv_id: int, body: AgvPatch, p: AdminDep, st: StateDep) -> dict[str, Any]:
    with st.db.session() as s:
        rec = s.get(AgvRecord, agv_id)
        if rec is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"AGV {agv_id} unknown")
        rec.display_name = body.display_name
    st.registry.set_display_name(agv_id, body.display_name)
    st.store.audit(p.username, p.role.value, "rename_agv", agv_id, {"display_name": body.display_name})
    return get_agv(agv_id, p, st)


@router.delete("/agvs/{agv_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_agv(agv_id: int, p: AdminDep, st: StateDep) -> None:
    if st.registry.is_online(agv_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "AGV is online; switch it off before deregistering")
    with st.db.session() as s:
        rec = s.get(AgvRecord, agv_id)
        if rec is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"AGV {agv_id} unknown")
        s.delete(rec)
    st.store.audit(p.username, p.role.value, "deregister_agv", agv_id)


@router.post("/agvs/{agv_id}/commands", response_model=CommandReply)
def send_command(agv_id: int, body: CommandBody, p: UserDep, st: StateDep) -> CommandReply:
    if body.command in LOCK_COMMANDS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "use POST/DELETE /agvs/{id}/control")
    return run_command(st, p, agv_id, body.command, body.params)


class VideoBody(BaseModel):
    camera: str = Field(min_length=1, max_length=32, pattern=r"^[a-z0-9_]+$")
    action: VideoAction


@router.post("/agvs/{agv_id}/video", response_model=VideoReply)
def video(agv_id: int, body: VideoBody, p: UserDep, st: StateDep) -> VideoReply:
    """Start, keep alive (every few seconds while the camera panel is open) or stop a camera stream. The reply
    carries the WHEP URL the UI plays directly from the AGV; the AGV stops the stream 15 s after the last
    keepalive. Start and stop are audited, keepalives are not."""
    if not st.registry.exists(agv_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"AGV {agv_id} unknown")
    reply = st.fleet.video(agv_id, VideoRequest(camera=body.camera, action=body.action))
    if body.action is not VideoAction.KEEPALIVE:
        st.store.audit(
            p.username,
            p.role.value,
            f"video_{body.action.value}",
            agv_id,
            {"camera": body.camera},
            ok=bool(reply and reply.ok),
            message=reply.message if reply else "no reply",
        )
    if reply is None:
        raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT, f"AGV {agv_id} did not answer")
    return reply


@router.post("/agvs/{agv_id}/control", response_model=ControlOut)
def acquire_control(agv_id: int, p: UserDep, st: StateDep) -> ControlOut:
    """Take the exclusive control lock (safety rule 5: one controller per AGV).

    A lock in use (drive socket open, or another user's lock that is not abandoned) is refused. A dead session
    left on the AGV by an app that closed, reloaded or crashed while driving is released first (audited), so
    control can be taken again; otherwise the AGV would stay in MANUAL, locked to a session nobody holds.
    """
    held = st.control.holder(agv_id)
    view = st.registry.view(agv_id)
    agv_status = (view or {}).get("status", {}) or {}
    agv_holder = str(agv_status.get("control_session", "") or "")
    if held is not None and st.control.awaiting_status(agv_id, float(agv_status.get("stamp", 0.0))):
        agv_holder = held.session_id  # the AGV granted this lock after its last status
    if held is not None and agv_holder == held.session_id:
        if st.control.is_live(agv_id):
            who = "you in another window" if held.username == p.username else held.username
            raise HTTPException(status.HTTP_409_CONFLICT, f"control is in use by {who}")
        if held.username != p.username and not st.control.is_abandoned(agv_id, held.session_id):
            raise HTTPException(status.HTTP_409_CONFLICT, f"control is held by {held.username}")
    if agv_holder:
        # Not in use (checked above), or unknown to this backend (e.g. it restarted): a dead session.
        previous = held.username if held is not None and held.session_id == agv_holder else ""
        st.store.audit(
            p.username,
            p.role.value,
            "control_takeover",
            agv_id,
            {"previous_user": previous, "reason": "session not in use"},
        )
        released = run_command(st, p, agv_id, CommandName.RELEASE_CONTROL, {"session_id": agv_holder})
        if not released.ok:
            raise HTTPException(status.HTTP_409_CONFLICT, released.message)
        if held is not None:
            st.control.clear(agv_id, held.session_id)
    session_id = st.control.new_session_id()
    reply = run_command(st, p, agv_id, CommandName.ACQUIRE_CONTROL, {"session_id": session_id})
    if not reply.ok:
        raise HTTPException(status.HTTP_409_CONFLICT, reply.message)
    st.control.set(ControlLock(agv_id, session_id, p.username, reply.stamp))
    return ControlOut(agv_id=agv_id, session_id=session_id, username=p.username)


@router.delete("/agvs/{agv_id}/control", status_code=status.HTTP_204_NO_CONTENT)
def release_control(agv_id: int, p: UserDep, st: StateDep) -> None:
    held = st.control.holder(agv_id)
    if held is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no control lock held")
    if held.username != p.username:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"control is held by {held.username}")
    run_command(st, p, agv_id, CommandName.RELEASE_CONTROL, {"session_id": held.session_id})
    st.control.clear(agv_id, held.session_id)


@router.post("/fleet/stop-all", response_model=StopAllOut)
def stop_all(body: StopAllBody, p: UserDep, st: StateDep) -> StopAllOut:
    """Broadcast plus a confirmed soft E-stop per known AGV. Allowed for every role."""
    ids = st.registry.ids()
    with ThreadPoolExecutor(max_workers=STOP_ALL_WORKERS) as pool:
        broadcast = pool.submit(st.fleet.stop_all, StopAllMsg(user=p.username, reason=body.reason))
        futures = {
            i: pool.submit(
                st.fleet.command,
                i,
                CommandRequest(command=CommandName.SOFT_ESTOP, user=p.username, role=p.role),
            )
            for i in ids
        }
        results = {i: f.result() for i, f in futures.items()}
        broadcast.result()
    unconfirmed = sorted(i for i, r in results.items() if r is None or not r.ok)
    for i, r in results.items():
        st.store.audit(
            p.username,
            p.role.value,
            "soft_estop",
            i,
            {"via": "stop_all"},
            ok=bool(r and r.ok),
            message=r.message if r else "no reply",
        )
    st.store.audit(
        p.username,
        p.role.value,
        "stop_all",
        None,
        {"reason": body.reason},
        ok=not unconfirmed,
        message=f"unconfirmed: {unconfirmed}" if unconfirmed else "all confirmed",
    )
    return StopAllOut(broadcast=True, results=results)
