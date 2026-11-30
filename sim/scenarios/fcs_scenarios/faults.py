"""P4.1 failure-injection scenarios: the real agent cores (as in scenarios.py) while things break.

- wifi-one: AGV-01 loses Wi-Fi for 60 s in the hall (3 AGVs on mission loops). It takes no new zone while cut off;
  the others take none while it is stale (< peer_gone_s); everyone recovers.
- wifi-all: all 3 AGVs lose Wi-Fi for 60 s. Nobody takes a zone while cut off; everyone recovers.
- pc-off-on: the PC is killed while an operator drives AGV-04 by hand and comes back 60 s later as a new backend
  instance. AGV-04 stops at once (dead-man), its control lock ends with the PC, the new PC can take control; the
  missions never notice.
- pi-reboot: AGV-03's Pi reboots inside the aisle zone M (down 45 s) while AGV-01 wants M. Nobody enters M while
  AGV-03 stands there; it boots into FAULT (HEARTBEAT-LOST) and does not move until an operator clears, enables and
  restarts it; then it gets out of M first.
- arduino-disconnect: AGV-03's Arduino USB link drops for 15 s while driving. It stops at once (contactor), FAULT +
  ARDUINO-LINK; no auto-resume once the link is back; operator clear + enable + resume continues the mission.
- stale-peer: AGV-03 (parked beside an intersection where 2 AGVs shuttle) hangs for good. No zone grant while it is
  stale; grants resume once it is gone (its last pose is far from the zone).

Every scenario also requires no collision, no two AGVs in one lock zone and no protective-field trip.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from fleet_api.models import CommandName, TeleopMsg

from . import scenarios as sc
from .checks import FOLLOW_MIN_GAP_M, safe
from .world import SimAgv, World, WorldParams

WARMUP_S = 90.0  # missions running before the injection
OUTAGE_S = 60.0  # Wi-Fi / PC outage
RECOVER_S = 300.0  # observed after the fault is gone (and the operator acted, where needed)
STALL_LIMIT_S = 180.0  # an AGV on a mission standing still longer than this after recovery = deadlock
REBOOT_DOWN_S = 45.0  # Pi reboot time (longer than peer_gone_s: peers see it go stale, then gone, then back)
REBOOT_ID = 3  # the AGV whose Pi reboots (it uses the aisle)
USB_DOWN_S = 15.0  # Arduino link outage
OPERATOR_DELAY_S = 30.0  # the operator acts this long after the fault is visible
OPERATOR_STEP_S = 1.0  # between two operator commands
STOP_SETTLE_S = 1.0  # after a power cut, positions are compared from this long later (watchdog + braking)
PC_CONTROL_TIMEOUT_S = 10.0  # AgentParams.control_pc_timeout_s (counted from the last heartbeat heard)
PEER_STALE_S, PEER_GONE_S = 1.0, 30.0  # TrafficParams.peer_stale_s / peer_gone_s
MANUAL_SPEED_M_S = 0.2


@dataclass
class Progress:
    """Stations reached and the longest standstill of every AGV on a mission (waits at stations excluded)."""

    w: World
    ids: list[int]
    visits: dict[int, int] = field(default_factory=dict)
    stalled_s: dict[int, float] = field(default_factory=dict)
    _still: dict[int, float] = field(default_factory=dict)
    _xy: dict[int, tuple[float, float]] = field(default_factory=dict)
    _at: dict[int, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.stations = [n for n in self.w.graph.nodes if n.type.value == "station"]
        for aid in self.ids:
            a = self.w.agvs[aid]
            self.visits[aid], self.stalled_s[aid], self._still[aid], self._xy[aid] = 0, 0.0, self.w.t, a.xy
            self._at[aid] = self._station(a)

    def _station(self, a: SimAgv) -> str:
        return next((n.id for n in self.stations if math.hypot(n.x - a.xy[0], n.y - a.xy[1]) < 0.1), "")

    def tick(self) -> None:
        t = self.w.t
        for aid in self.ids:
            a = self.w.agvs[aid]
            if math.hypot(a.xy[0] - self._xy[aid][0], a.xy[1] - self._xy[aid][1]) > 0.05:
                self._xy[aid], self._still[aid] = a.xy, t
            near = self._station(a)
            if near and a.core.status().mission.state.value == "waiting":
                self._still[aid] = t  # waiting at a station on purpose
            self.stalled_s[aid] = max(self.stalled_s[aid], t - self._still[aid])
            if near and self._at[aid] != near:
                self.visits[aid] += 1
            self._at[aid] = near

    def run(self, seconds: float, on_tick: Callable[[World], None] | None = None) -> None:
        for _ in range(round(seconds / self.w.p.dt_s)):
            self.w.step()
            self.tick()
            if on_tick is not None:
                on_tick(self.w)


Missions = dict[int, tuple[str, str, list[str]]]  # AGV id -> (mission id, start node, stations of the loop)
AISLE_MISSIONS: Missions = {**sc.SOAK_MISSIONS, 1: ("loop-1a", "S4", ["S2", "S3"])}  # AGV-01 also goes S2 -> S3


def _hall(params: WorldParams | None, extra: dict[int, tuple[float, float, float]] | None = None,
          pc: str = "", missions: Missions | None = None) -> World:
    """The soak hall with its 3 AGVs on their mission loops (plus `extra` idle AGVs at poses). In the hall only the
    way from S2 to S3 uses the aisle (zone M, southbound)."""
    missions = missions or sc.SOAK_MISSIONS
    w = World(sc.hall_graph(), params)
    if pc:
        w.set_pc(True, pc)
    starts: dict[int, str | tuple[float, float, float]] = {aid: s for aid, (_, s, _) in missions.items()}
    starts.update(extra or {})
    w.fleet(starts)
    for aid, (mid, _, stops) in missions.items():
        w.start_mission(aid, sc.shuttle(mid, stops))
    return w


def _grants(a: SimAgv, t0: float, t1: float, zone: str = "") -> list[str]:
    """Zone grants of the AGV in (t0, t1], optionally of one zone only."""
    return [f"{t:.1f} {e}" for t, e in a.log if t0 < t <= t1 and "granted" in e and (not zone or f"zone {zone} " in e)]


def _seen_states(w: World, ids: list[int]) -> tuple[dict[int, set[str]], Callable[[World], None]]:
    seen: dict[int, set[str]] = {aid: set() for aid in ids}

    def tick(world: World) -> None:
        for aid in ids:
            if not world.agvs[aid].agent_down:  # a rebooting Pi has no state
                seen[aid].add(world.agvs[aid].core.state.value)
    return seen, tick


def _operator(a: SimAgv, w: World, *commands: tuple[CommandName, dict[str, Any]]) -> list[str]:
    """Operator commands in order, `OPERATOR_STEP_S` apart (a person clicking through); returns the refusals."""
    out = []
    for c, p in commands:
        ok, msg = a.cmd(c, w.t, **p)
        if not ok:
            out.append(f"{c.value}: {msg}")
        w.run(OPERATOR_STEP_S)
    return out


def _recovery(r: sc.Result, ids: list[int], states: tuple[str, ...] = ("RUNNING_MISSION",)) -> list[str]:
    out = []
    visits, stalled, final = r.extra["visits"], r.extra["stalled_s"], r.states
    for aid in ids:
        if visits[aid] < 1:
            out.append(f"AGV-{aid:02d} reached no station in the {RECOVER_S:.0f} s after recovery")
        if stalled[aid] > STALL_LIMIT_S:
            out.append(f"AGV-{aid:02d} stood still {stalled[aid]:.0f} s after recovery (deadlock?)")
        if final[aid] not in states:
            out.append(f"AGV-{aid:02d} ended in {final[aid]}")
    return out


# ---------------------------------------------------------------- Wi-Fi loss
def wifi_loss(cut: tuple[int, ...], params: WorldParams | None = None) -> sc.Result:
    name = "wifi-all" if len(cut) == len(sc.SOAK_MISSIONS) else "wifi-one"
    w = _hall(params)
    try:
        w.run(WARMUP_S)
        t_cut = w.t
        for aid in cut:
            w.agvs[aid].net_down = True
        ids = list(w.agvs)
        seen, watch = _seen_states(w, ids)
        w.run(OUTAGE_S, each=watch)
        t_back = w.t
        for aid in cut:
            w.agvs[aid].net_down = False
        prog = Progress(w, ids)
        prog.run(RECOVER_S)
        cut_grants = {aid: _grants(w.agvs[aid], t_cut + w.p.dt_s, t_back) for aid in cut}
        stale_grants = {aid: _grants(a, t_cut + PEER_STALE_S + 0.1, t_cut + PEER_GONE_S - 0.1)
                        for aid, a in w.agvs.items() if aid not in cut}
        return sc._result(name, w, {}, cut=list(cut), cut_grants=cut_grants, stale_grants=stale_grants,
                          states_during=seen, visits=prog.visits, stalled_s={k: round(v) for k, v in
                                                                             prog.stalled_s.items()})
    finally:
        w.close()


def check_wifi(r: sc.Result) -> list[str]:
    out = safe(r, FOLLOW_MIN_GAP_M)
    for aid, g in r.extra["cut_grants"].items():
        if g:
            out.append(f"AGV-{aid:02d} took a zone while cut off: {g}")
    for aid, g in r.extra["stale_grants"].items():
        if g:
            out.append(f"AGV-{aid:02d} took a zone while a cut-off AGV was stale: {g}")
    for aid, states in r.extra["states_during"].items():
        if states - {"RUNNING_MISSION"}:
            out.append(f"AGV-{aid:02d} left its mission during the outage: {sorted(states)}")
    return out + _recovery(r, list(r.final))


# ---------------------------------------------------------------- PC off and on
def pc_off_on(params: WorldParams | None = None) -> sc.Result:
    w = _hall(params, extra={4: (24.0, -4.0, -math.pi / 2)}, pc="pc-A")
    try:
        a4 = w.agvs[4]
        refused = _operator(a4, w, (CommandName.ACQUIRE_CONTROL, {"session_id": "s1"}))
        seq = 0

        def drive(session: str, seconds: float) -> bool:
            nonlocal seq
            accepted = True
            for _ in range(round(seconds / w.p.dt_s)):
                seq += 1
                accepted &= a4.core.handle_teleop(TeleopMsg(session_id=session, seq=seq, vx=MANUAL_SPEED_M_S,
                                                            deadman=True), w.t)
                w.step()
            return accepted
        drive("s1", 5.0)
        speed_before = a4.speed
        mission_ids = list(sc.SOAK_MISSIONS)
        seen, watch = _seen_states(w, mission_ids)
        t_kill = w.t
        w.set_pc(False)  # the PC process is killed: no more teleop, no heartbeats
        w.run(5.0, each=watch, until=lambda world: a4.speed == 0.0)
        stop_s = w.t - t_kill
        w.run(OUTAGE_S - stop_s, each=watch)
        drop = [t - t_kill for t, e in a4.log if t > t_kill and "manual control ended (PC silent" in e]
        state_off = a4.core.state.value
        w.set_pc(True, "pc-B")  # a new backend instance: its control locks are empty
        w.run(2.0, each=watch)
        old_session_ok = a4.core.handle_teleop(TeleopMsg(session_id="s1", seq=seq + 1, vx=MANUAL_SPEED_M_S,
                                                         deadman=True), w.t)
        refused += _operator(a4, w, (CommandName.ACQUIRE_CONTROL, {"session_id": "s2"}))
        y0 = a4.xy[1]
        new_ok = drive("s2", 3.0)
        moved_new = abs(a4.xy[1] - y0)
        refused += _operator(a4, w, (CommandName.RELEASE_CONTROL, {"session_id": "s2"}))
        prog = Progress(w, mission_ids)
        prog.run(RECOVER_S, watch)
        return sc._result("pc-off-on", w, {}, speed_before=round(speed_before, 2), stop_s=round(stop_s, 2),
                          drop_s=round(drop[0], 1) if drop else None, state_off=state_off,
                          old_session_ok=old_session_ok, new_ok=new_ok, moved_new=round(moved_new, 2),
                          refused=refused, mission_states=seen, visits=prog.visits,
                          stalled_s={k: round(v) for k, v in prog.stalled_s.items()})
    finally:
        w.close()


def check_pc(r: sc.Result) -> list[str]:
    e = r.extra
    out = safe(r, FOLLOW_MIN_GAP_M)
    if e["refused"]:
        out.append(f"operator commands refused: {e['refused']}")
    if e["speed_before"] < MANUAL_SPEED_M_S * 0.9:
        out.append(f"AGV-04 was not driving by hand before the PC died ({e['speed_before']} m/s)")
    if e["stop_s"] > 1.0:
        out.append(f"AGV-04 took {e['stop_s']} s to stop after the PC died (dead-man 0.3 s + braking)")
    if e["drop_s"] is None or not PC_CONTROL_TIMEOUT_S - 1.0 <= e["drop_s"] <= PC_CONTROL_TIMEOUT_S + 1.0:
        out.append(f"manual control did not end {PC_CONTROL_TIMEOUT_S:.0f} s after the PC died ({e['drop_s']})")
    if e["state_off"] != "IDLE":
        out.append(f"AGV-04 is {e['state_off']} with the PC off, expected IDLE")
    if e["old_session_ok"]:
        out.append("the dead PC's control session still drives AGV-04")
    if not e["new_ok"] or e["moved_new"] < 0.3:
        out.append("the restarted PC could not drive AGV-04")
    for aid, states in e["mission_states"].items():
        if states != {"RUNNING_MISSION"}:
            out.append(f"AGV-{aid:02d} mission disturbed by the PC outage: {sorted(states)}")
    return out + _recovery(r, list(sc.SOAK_MISSIONS))


# ---------------------------------------------------------------- Pi reboot mid-mission
def pi_reboot(params: WorldParams | None = None) -> sc.Result:
    """AGV-03 (loop S3 -> S4 -> S1 -> S2) drives south through the aisle M from S2 to S3; its Pi reboots in the middle.
    AGV-01 shuttles S2 <-> S3, so it wants M while AGV-03 stands in it (stale, gone, then back without its lock)."""
    w = _hall(params, missions=AISLE_MISSIONS)
    rid = REBOOT_ID
    try:
        a = w.agvs[rid]
        in_aisle = w.run(900.0, until=lambda world: abs(a.xy[0] - 10.0) < 0.1 and 4.0 < a.xy[1] < 6.0)
        held_m = "M" in a.core.traffic.held()
        t_reboot = w.t
        w.reboot(rid, REBOOT_DOWN_S)
        seen, watch = _seen_states(w, [rid])
        w.run(STOP_SETTLE_S)
        xy = a.xy
        w.run(REBOOT_DOWN_S - STOP_SETTLE_S + OPERATOR_DELAY_S, each=watch)
        t_restart = next(t for t, e in a.log if e == "agent restarted")
        booted = [t - t_restart for t, e in a.log if t >= t_restart and "boot complete" in e]
        state_before_op = a.core.state.value
        moved = math.hypot(a.xy[0] - xy[0], a.xy[1] - xy[1])
        t_op = w.t
        others_m = {aid: _grants(b, t_reboot, t_op, "M") for aid, b in w.agvs.items() if aid != rid}
        stale = {aid: _grants(b, t_reboot + PEER_STALE_S + 0.1, t_reboot + PEER_GONE_S - 0.1)
                 for aid, b in w.agvs.items() if aid != rid}
        mid = AISLE_MISSIONS[rid][0]
        refused = _operator(a, w, (CommandName.CLEAR_FAULTS, {}), (CommandName.ENABLE_MOTION, {}),
                            (CommandName.START_MISSION, {"mission_id": mid}))
        wanted_m = any("zone M granted" in e for t, e in w.agvs[1].log if t > t_op)
        prog = Progress(w, list(w.agvs))
        prog.run(RECOVER_S)
        wanted_m = wanted_m or any("zone M granted" in e for t, e in w.agvs[1].log if t > t_op)
        return sc._result("pi-reboot", w, {}, in_aisle=in_aisle and held_m, booted_s=booted[0] if booted else None,
                          states_down=seen[rid], state_before_op=state_before_op, moved=round(moved, 3),
                          others_m=others_m, stale_grants=stale, agv1_crossed_m_after=wanted_m, refused=refused,
                          visits=prog.visits,
                          stalled_s={k: round(v) for k, v in prog.stalled_s.items()})
    finally:
        w.close()


def check_reboot(r: sc.Result) -> list[str]:
    e = r.extra
    out = safe(r, FOLLOW_MIN_GAP_M)
    if not e["in_aisle"]:
        out.append(f"AGV-{REBOOT_ID:02d} never stood in the aisle zone M holding it (setup)")
    if e["booted_s"] is None or e["booted_s"] > 1.0:
        out.append(f"AGV-{REBOOT_ID:02d} did not finish booting at once after the restart ({e['booted_s']})")
    if e["state_before_op"] != "FAULT":
        out.append(f"AGV-{REBOOT_ID:02d} is {e['state_before_op']} after the reboot, expected FAULT (HEARTBEAT-LOST)")
    if "RUNNING_MISSION" in e["states_down"] or e["moved"] > 0.0:
        out.append(f"AGV-{REBOOT_ID:02d} resumed by itself after the reboot (moved {e['moved']} m)")
    for aid, g in e["others_m"].items():
        if g:
            out.append(f"AGV-{aid:02d} was granted M while AGV-{REBOOT_ID:02d} stood in it: {g}")
    if not e["agv1_crossed_m_after"]:
        out.append("AGV-01 never crossed the aisle after the reboot (setup: it must compete for M)")
    for aid, g in e["stale_grants"].items():
        if g:
            out.append(f"AGV-{aid:02d} took a zone while AGV-{REBOOT_ID:02d} was stale: {g}")
    if e["refused"]:
        out.append(f"operator commands refused: {e['refused']}")
    return out + _recovery(r, list(r.final))


# ---------------------------------------------------------------- Arduino disconnect
def arduino_disconnect(params: WorldParams | None = None) -> sc.Result:
    w = _hall(params)
    try:
        a = w.agvs[3]
        driving = w.run(900.0, until=lambda world: abs(a.xy[0] - 20.0) < 0.1 and 3.0 < a.xy[1] < 7.0
                        and a.speed > 0.3)
        t_dc = w.t
        a.usb_connected = False
        w.run(2.0, until=lambda world: a.speed == 0.0)
        stop_s = w.t - t_dc
        seen, watch = _seen_states(w, [3])
        alarms: set[str] = set()

        def tick(world: World) -> None:
            watch(world)
            alarms.update(a.core.alarms)
        w.run(USB_DOWN_S - stop_s, each=tick)
        state_dc = a.core.state.value
        a.usb_connected = True
        xy = a.xy
        w.run(OPERATOR_DELAY_S, each=tick)
        moved = math.hypot(a.xy[0] - xy[0], a.xy[1] - xy[1])
        state_before_op = a.core.state.value
        refused = _operator(a, w, (CommandName.CLEAR_FAULTS, {}), (CommandName.ENABLE_MOTION, {}),
                            (CommandName.RESUME, {}))
        prog = Progress(w, list(w.agvs))
        prog.run(RECOVER_S)
        return sc._result("arduino-disconnect", w, {}, driving=driving, stop_s=round(stop_s, 2), state_dc=state_dc,
                          states_out=seen[3], link_alarms=sorted(alarms), moved=round(moved, 3),
                          state_before_op=state_before_op, refused=refused, visits=prog.visits,
                          stalled_s={k: round(v) for k, v in prog.stalled_s.items()})
    finally:
        w.close()


def check_arduino(r: sc.Result) -> list[str]:
    e = r.extra
    out = safe(r, FOLLOW_MIN_GAP_M)
    if not e["driving"]:
        out.append("AGV-03 never drove along lane e (setup)")
    if e["stop_s"] > 0.5:
        out.append(f"AGV-03 took {e['stop_s']} s to stop after the Arduino link dropped")
    if e["state_dc"] != "FAULT" or "ARDUINO-LINK" not in e["link_alarms"]:
        out.append(f"AGV-03 is {e['state_dc']} with alarms {e['link_alarms']}, expected FAULT + ARDUINO-LINK")
    if e["moved"] > 0.0 or "RUNNING_MISSION" in e["states_out"]:
        out.append(f"AGV-03 resumed by itself after the link returned (moved {e['moved']} m)")
    if e["state_before_op"] != "FAULT":
        out.append(f"AGV-03 is {e['state_before_op']} after the link returned, expected FAULT (latched)")
    if e["refused"]:
        out.append(f"operator commands refused: {e['refused']}")
    return out + _recovery(r, list(r.final))


# ---------------------------------------------------------------- stale peer
def stale_peer(params: WorldParams | None = None) -> sc.Result:
    w = World(sc.plus_graph(), params)
    try:
        w.fleet({1: "W", 2: "S", 3: (0.0, 6.0, 0.0)})
        w.start_mission(1, sc.shuttle("ew", ["E", "W"], graph_id="plus"))
        w.start_mission(2, sc.shuttle("sn", ["N", "S"], graph_id="plus"))
        w.run(WARMUP_S)
        t_hang = w.t
        w.hang(3)
        prog = Progress(w, [1, 2])
        prog.run(PEER_GONE_S)
        prog = Progress(w, [1, 2])  # recovery counted from the moment AGV-03 is gone
        prog.run(RECOVER_S)
        stale = {aid: _grants(w.agvs[aid], t_hang + PEER_STALE_S + 0.1, t_hang + PEER_GONE_S - 0.1) for aid in (1, 2)}
        after = {aid: len(_grants(w.agvs[aid], t_hang + PEER_GONE_S, w.t)) for aid in (1, 2)}
        return sc._result("stale-peer", w, {}, stale_grants=stale, grants_after=after,
                          hung_moved=w.agvs[3].distance_m, visits=prog.visits,
                          stalled_s={k: round(v) for k, v in prog.stalled_s.items()})
    finally:
        w.close()


def check_stale(r: sc.Result) -> list[str]:
    e = r.extra
    out = safe(r)
    for aid, g in e["stale_grants"].items():
        if g:
            out.append(f"AGV-{aid:02d} took a zone while AGV-03 was stale: {g}")
    for aid, n in e["grants_after"].items():
        if n == 0:
            out.append(f"AGV-{aid:02d} took no zone after AGV-03 was gone")
    if e["hung_moved"] > 0.0:
        out.append("the hung AGV moved")
    return out + _recovery(r, [1, 2])


Scenario = Callable[[WorldParams | None], sc.Result]
FAULT_CHECKS: dict[str, tuple[Scenario, Callable[[sc.Result], list[str]]]] = {
    "wifi-one": (lambda p: wifi_loss((1,), p), check_wifi),
    "wifi-all": (lambda p: wifi_loss((1, 2, 3), p), check_wifi),
    "pc-off-on": (pc_off_on, check_pc),
    "pi-reboot": (pi_reboot, check_reboot),
    "arduino-disconnect": (arduino_disconnect, check_arduino),
    "stale-peer": (stale_peer, check_stale),
}
