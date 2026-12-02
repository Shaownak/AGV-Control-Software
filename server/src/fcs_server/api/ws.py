"""WebSocket endpoints: /ws/telemetry (fan-out) and /ws/teleop/{agv_id} (manual drive)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from fleet_api.limits import clamp_velocity
from fleet_api.models import AgvState, CommandName, TeleopMsg

from ..security import Principal
from ..state import AppState
from .agvs import run_command
from .deps import principal_from_token

log = logging.getLogger(__name__)
router = APIRouter()

WS_POLICY_VIOLATION = 1008
WS_UNAUTHORIZED = 4401
WS_FORBIDDEN = 4403
IDLE_CHECK_MARGIN_S = 0.5  # wait a little past the idle limit before checking the lock again

_release_tasks: set[asyncio.Task[None]] = set()  # strong references until each task finishes


def _state(ws: WebSocket) -> AppState:
    state: AppState = ws.app.state.fcs
    return state


async def _authenticate(ws: WebSocket, st: AppState) -> Principal | None:
    token = ws.query_params.get("token", "")
    try:
        return principal_from_token(st, token)
    except HTTPException:
        await ws.close(code=WS_UNAUTHORIZED, reason="invalid token")
        return None


@router.websocket("/ws/telemetry")
async def telemetry(ws: WebSocket) -> None:
    st = _state(ws)
    await ws.accept()
    p = await _authenticate(ws, st)
    if p is None:
        return
    s = st.settings
    config = {
        "telemetry_hz": s.telemetry_hz,
        "stale_after_s": s.stale_after_s,
        "offline_timeout_s": s.offline_timeout_s,
        "user": p.username,
        "role": p.role.value,
    }
    await st.hub.serve(ws, p.username, config)


def _num(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return 0.0
    f = float(value)
    return f if math.isfinite(f) else 0.0


@router.websocket("/ws/teleop/{agv_id}")
async def teleop(ws: WebSocket, agv_id: int) -> None:
    """Forward joystick input at the client's rate (20 Hz).

    The AGV's 300 ms dead-man stops it if this connection stalls.
    """
    st = _state(ws)
    await ws.accept()
    p = await _authenticate(ws, st)
    if p is None:
        return
    session_id = ws.query_params.get("session", "")
    if not st.control.check(agv_id, session_id, p.username):
        await ws.close(code=WS_FORBIDDEN, reason="you do not hold the control lock for this AGV")
        return
    st.store.audit(p.username, p.role.value, "teleop_start", agv_id, {"session_id": session_id})
    st.control.attach(agv_id, session_id)
    lim = st.limits
    seq = 0
    try:
        while True:
            msg = await ws.receive_json()
            if not isinstance(msg, dict):
                continue
            if not st.control.check(agv_id, session_id, p.username):
                await ws.close(code=WS_FORBIDDEN, reason="control lock lost")
                break
            st.control.touch(agv_id, session_id)
            view = st.registry.view(agv_id) or {}
            status = view.get("status") or {}
            if (
                seq > 0
                and status
                and (
                    status.get("state") != AgvState.MANUAL.value
                    or status.get("control_session") != session_id
                )
            ):
                # The AGV dropped manual control (E-stop, fault, ...): tell the driver; the AGV ignores input.
                await ws.send_json({"type": "lost_control", "state": status.get("state")})
            vx, vy, wz = clamp_velocity(
                _num(msg.get("vx")),
                _num(msg.get("vy")),
                _num(msg.get("wz")),
                lim.manual_max_speed_m_s,
                lim.max_yaw_rate_rad_s,
            )
            seq += 1
            st.fleet.teleop(
                agv_id,
                TeleopMsg(
                    session_id=session_id,
                    seq=seq,
                    vx=vx,
                    vy=vy,
                    wz=wz,
                    deadman=bool(msg.get("deadman", False)),
                ),
            )
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        with contextlib.suppress(Exception):
            st.fleet.teleop(agv_id, TeleopMsg(session_id=session_id, seq=seq + 1, deadman=False))
        st.store.audit(
            p.username, p.role.value, "teleop_end", agv_id, {"session_id": session_id, "messages": seq}
        )
        st.control.detach(agv_id, session_id)
        task = asyncio.create_task(_release_if_abandoned(st, p, agv_id, session_id))
        _release_tasks.add(task)
        task.add_done_callback(_release_tasks.discard)


async def _release_if_abandoned(st: AppState, p: Principal, agv_id: int, session_id: str) -> None:
    """After the last drive socket closed: if the holder neither reconnected nor released within the idle
    limit (app closed, reloaded or crashed), release the lock so the AGV leaves MANUAL (audited as holder).
    """
    await asyncio.sleep(st.control.idle_release_s + IDLE_CHECK_MARGIN_S)
    if not st.control.is_abandoned(agv_id, session_id):
        return
    st.store.audit(p.username, p.role.value, "control_auto_release", agv_id, {"session_id": session_id})
    try:
        params = {"session_id": session_id}
        await asyncio.to_thread(run_command, st, p, agv_id, CommandName.RELEASE_CONTROL, params)
    except HTTPException as exc:  # AGV offline or did not answer; the lock is dropped either way
        log.warning("auto-release of AGV %s control failed: %s", agv_id, exc.detail)
    st.control.clear(agv_id, session_id)
