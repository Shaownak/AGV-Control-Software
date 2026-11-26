"""Mission runner: runs a stored mission program step by step as behaviour trees (docs/mission_format.md).

The agent owns one runner while a mission (or a single go-to-node) is active and ticks it at 20 Hz. Rules
(`charge_below_pct`) are checked at step boundaries and insert a charging detour. Pause / an E-stop halt the
current step; resume starts that step over (a go_to re-plans from where the AGV stands). Nothing here resumes
by itself: the agent calls `resume` only on an operator command.
"""

from __future__ import annotations

import math

from fleet_api.formats import MissionProgram, MissionStep, NodeType, StepType
from fleet_api.models import MissionProgress, MissionRunState

from .bt import ChargeUntil, Dock, GoToStation, Node, Sequence, Status, WaitForSignal, WaitSeconds
from .context import Board, Context


def step_tree(step: MissionStep, ctx: Context) -> Node | None:
    """Behaviour tree of one step (None for `loop`, which the runner handles)."""
    if step.type is StepType.GO_TO:
        return GoToStation(step.target, step.loaded_after)
    if step.type is StepType.DOCK:
        return Dock(step.target, ctx.params.dock_speed_m_s)
    if step.type is StepType.WAIT_S:
        return WaitSeconds(step.value)
    if step.type is StepType.WAIT_FOR_SIGNAL:
        return WaitForSignal(step.target, step.timeout_s)
    if step.type is StepType.CHARGE_UNTIL_PCT:
        return ChargeUntil(step.value)
    return None


class MissionRunner:
    def __init__(self, program: MissionProgram, label: str = "") -> None:
        self.program = program
        self.label = label or program.mission_id
        self.state = MissionRunState.RUNNING
        self.step = 0
        self.loops_done = 0
        self.board = Board()
        self.tree: Node | None = None
        self.detour: Node | None = None  # charging detour inserted by a rule
        self.message = ""  # why it failed / stopped

    # ---------------------------------------------------------------- status
    @property
    def active(self) -> bool:
        return self.state in (MissionRunState.RUNNING, MissionRunState.WAITING)

    @property
    def finished(self) -> bool:
        return self.state in (MissionRunState.DONE, MissionRunState.FAILED, MissionRunState.CANCELLED)

    @property
    def charging(self) -> bool:
        return self.active and self.board.charging

    def progress(self) -> MissionProgress:
        return MissionProgress(mission_id=self.label, step=min(self.step, len(self.program.steps)),
                               step_count=len(self.program.steps), state=self.state)

    def needed_zones(self) -> frozenset[str]:
        """Zones the run still needs (kept while it is active)."""
        return self.board.route_zones if self.active else frozenset()

    # ---------------------------------------------------------------- control
    def pause(self, ctx: Context, reason: str) -> None:
        ctx.board = self.board  # the nodes of this run share its blackboard
        if not self.active:
            return
        self._halt(ctx)
        self.state = MissionRunState.PAUSED
        self.message = reason
        ctx.emit(f"{self.label} paused at step {self.step + 1}: {reason}")

    def resume(self, ctx: Context) -> None:
        ctx.board = self.board  # the nodes of this run share its blackboard
        if self.state is not MissionRunState.PAUSED:
            return
        self.state = MissionRunState.RUNNING
        self.message = ""
        for node in (self.tree, self.detour):
            if node is not None:
                node.reset()
        ctx.emit(f"{self.label} resumed at step {self.step + 1}")

    def cancel(self, ctx: Context, reason: str) -> None:
        ctx.board = self.board  # the nodes of this run share its blackboard
        if self.finished:
            return
        self._halt(ctx)
        self.state = MissionRunState.CANCELLED
        self.message = reason
        ctx.emit(f"{self.label} cancelled: {reason}")

    def _halt(self, ctx: Context) -> None:
        for node in (self.detour, self.tree):
            if node is not None:
                node.halt(ctx)
        self.board.charging = False
        self.board.waiting = ""

    # ---------------------------------------------------------------- tick
    def tick(self, ctx: Context) -> None:
        ctx.board = self.board  # the nodes of this run share its blackboard
        if not self.active:
            return
        if self.detour is not None:
            st = self.detour.tick(ctx)
            if st is Status.SUCCESS:
                self.detour = None
                ctx.emit(f"{self.label}: charging detour done, continuing with step {self.step + 1}")
            elif st is Status.FAILURE:
                self._fail(ctx, f"charging detour failed: {self.board.failure}")
            self._update_wait()
            return
        if self.tree is None and not self._enter_step(ctx):
            return
        assert self.tree is not None
        st = self.tree.tick(ctx)
        if st is Status.SUCCESS:
            self._next_step(ctx)
        elif st is Status.FAILURE:
            self._fail(ctx, f"step {self.step + 1} ({self.program.steps[self.step].type.value}) failed: "
                            f"{self.board.failure or 'unknown reason'}")
        self._update_wait()

    def _update_wait(self) -> None:
        if self.active:
            self.state = MissionRunState.WAITING if self.board.waiting else MissionRunState.RUNNING

    def _enter_step(self, ctx: Context) -> bool:
        """Build the current step's tree; handles `loop`. False when the run ended."""
        while True:
            if self.step >= len(self.program.steps):
                self._done(ctx)
                return False
            step = self.program.steps[self.step]
            if step.type is StepType.LOOP:
                self.loops_done += 1
                if step.value == 0 or self.loops_done < step.value:
                    self.step = 0
                    ctx.emit(f"{self.label}: loop {self.loops_done} done")
                    if self._check_rules(ctx):
                        return False
                    continue
                self._done(ctx)
                return False
            self.tree = step_tree(step, ctx)
            return True

    def _next_step(self, ctx: Context) -> None:
        self.tree = None
        self.step += 1
        self.board.route = None
        if self.step < len(self.program.steps):
            ctx.emit(f"{self.label} step {self.step + 1}/{len(self.program.steps)}: "
                     f"{self.program.steps[self.step].type.value} {self.program.steps[self.step].target}".rstrip())
        self._check_rules(ctx)

    def _check_rules(self, ctx: Context) -> bool:
        """At a step boundary: start a charging detour if a rule asks for it. True if one started."""
        if self.detour is not None:
            return False
        for rule in self.program.rules:
            if ctx.state.battery_pct >= rule.value:
                continue
            target = rule.target or self._nearest_charger(ctx)
            if not target:
                ctx.emit(f"battery {ctx.state.battery_pct:.0f}% < {rule.value:.0f}% but the graph has no charger")
                return False
            node = ctx.planner.nodes.get(target)
            go: Node = (Dock(target, ctx.params.dock_speed_m_s) if node is not None and node.type is NodeType.DOCK
                        else GoToStation(target))
            self.detour = Sequence([go, ChargeUntil(rule.resume_above_pct)])
            ctx.emit(f"battery {ctx.state.battery_pct:.0f}% < {rule.value:.0f}%: charging at {target} up to "
                     f"{rule.resume_above_pct:.0f}%")
            return True
        return False

    @staticmethod
    def _nearest_charger(ctx: Context) -> str:
        x, y, _ = ctx.state.pose
        chargers = [n for n in ctx.planner.graph.nodes if n.type in (NodeType.CHARGER, NodeType.DOCK)]
        if not chargers:
            return ""
        return min(chargers, key=lambda n: math.hypot(n.x - x, n.y - y)).id

    def _done(self, ctx: Context) -> None:
        self.tree = None
        self.state = MissionRunState.DONE
        self.board.path = []
        ctx.emit(f"{self.label} complete")

    def _fail(self, ctx: Context, reason: str) -> None:
        self._halt(ctx)
        self.state = MissionRunState.FAILED
        self.message = reason
        self.board.path = []
        ctx.emit(f"{self.label} failed: {reason}")
