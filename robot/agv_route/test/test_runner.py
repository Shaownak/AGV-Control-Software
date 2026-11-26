import math
from typing import Any

from agv_route.runner import MissionRunner
from conftest import World, make_world
from fleet_api.formats import MissionProgram, RouteGraph
from fleet_api.models import MissionRunState


def program(steps: list[dict[str, Any]], rules: list[dict[str, Any]] | None = None) -> MissionProgram:
    return MissionProgram.model_validate({"mission_id": "loop_a", "version": 1, "route_graph_id": "g",
                                          "steps": steps, "rules": rules or []})


def run(w: World, runner: MissionRunner, seconds: float, dt: float = 0.05, charge_pct_s: float = 0.0) -> None:
    t = 0.0
    while t < seconds and not runner.finished:
        w.ctx.now += dt
        w.sync()
        w.ctx.alarms = set()
        runner.tick(w.ctx)
        w.robot.step(dt)
        if runner.charging:
            w.robot.battery_pct = min(100.0, w.robot.battery_pct + charge_pct_s * dt)
        t += dt


def test_mission_loop_runs_to_completion(plus: RouteGraph) -> None:
    w = make_world(plus, (0.0, 0.0, 0.0))
    runner = MissionRunner(program([
        {"type": "go_to", "target": "E", "loaded_after": True},
        {"type": "wait_s", "value": 2},
        {"type": "go_to", "target": "W", "loaded_after": False},
        {"type": "loop", "value": 2},
    ]))
    run(w, runner, 5.0)
    assert runner.progress().step == 0 and runner.state is MissionRunState.RUNNING
    run(w, runner, 300.0)
    assert runner.state is MissionRunState.DONE
    assert w.loaded == [True, False, True, False]
    assert any("loop 1 done" in e for e in w.events) and w.events[-1] == "loop_a complete"
    assert math.hypot(w.robot.pose[0], w.robot.pose[1]) < 0.05


def test_waiting_state_and_signal(plus: RouteGraph) -> None:
    w = make_world(plus, (0.0, 0.0, 0.0))
    runner = MissionRunner(program([{"type": "wait_for_signal", "target": "go"}, {"type": "go_to", "target": "X"}]))
    run(w, runner, 1.0)
    assert runner.state is MissionRunState.WAITING and runner.progress().step == 0
    w.ctx.signals.add("go")
    run(w, runner, 30.0)
    assert runner.state is MissionRunState.DONE


def test_charge_rule_inserts_detour(plus: RouteGraph) -> None:
    w = make_world(plus, (0.0, 0.0, 0.0))
    w.robot.battery_pct = 20.0
    runner = MissionRunner(program(
        [{"type": "go_to", "target": "X"}, {"type": "go_to", "target": "W"}],
        [{"type": "charge_below_pct", "value": 25, "target": "C", "resume_above_pct": 30}]))
    run(w, runner, 200.0, charge_pct_s=1.0)
    assert runner.state is MissionRunState.DONE
    assert any("charging at C up to 30%" in e for e in w.events)
    assert w.robot.battery_pct >= 30.0


def test_pause_resume_and_cancel(plus: RouteGraph) -> None:
    w = make_world(plus, (0.0, 0.0, 0.0))
    runner = MissionRunner(program([{"type": "go_to", "target": "E"}]))
    run(w, runner, 4.0)
    runner.pause(w.ctx, "operator")
    assert runner.state is MissionRunState.PAUSED and w.robot.cancels == 1
    before = w.robot.pose
    run(w, runner, 3.0)
    assert w.robot.pose == before  # paused: nothing moves, nothing resumes by itself
    runner.resume(w.ctx)
    run(w, runner, 60.0)
    assert runner.state is MissionRunState.DONE
    runner2 = MissionRunner(program([{"type": "go_to", "target": "W"}]))
    run(w, runner2, 2.0)
    runner2.cancel(w.ctx, "operator")
    assert runner2.state is MissionRunState.CANCELLED and runner2.finished


def test_unreachable_target_fails(plus: RouteGraph) -> None:
    w = make_world(plus, (10.0, 5.0, 0.0))  # at the dead-end dock
    runner = MissionRunner(program([{"type": "go_to", "target": "W"}]))
    run(w, runner, 1.0)
    assert runner.state is MissionRunState.FAILED
    assert "no path to W" in runner.message
