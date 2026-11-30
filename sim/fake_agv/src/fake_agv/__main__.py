"""CLI: python -m fake_agv --count 5 [--auto-start] [--fault 3:estop@30+10] ..."""

from __future__ import annotations

import argparse
import logging
import re
import signal
import tempfile
import threading
import time
from pathlib import Path

from fleet_api.formats import MissionProgram, RouteGraph
from fleet_api.session import ZenohSettings

from . import demo_site
from .fleet import FakeFleet, FleetRates, ScheduledFault, build_fleet
from .sim_agv import FaultKind

DEFAULT_LISTEN = "tcp/127.0.0.1:7447"
_FAULT_RE = re.compile(r"^(?P<agv>\d{1,3}):(?P<kind>[a-z_]+)@(?P<at>\d+(\.\d+)?)(\+(?P<dur>\d+(\.\d+)?))?$")


def parse_fault(text: str) -> ScheduledFault:
    """`<agv>:<kind>@<seconds>[+<duration>]`, e.g. `3:estop@30` or `2:comm_drop@20+15`."""
    m = _FAULT_RE.match(text)
    if not m:
        raise argparse.ArgumentTypeError(f"bad fault spec {text!r}; expected AGV:KIND@SECONDS[+DURATION]")
    try:
        kind = FaultKind(m["kind"])
    except ValueError as exc:
        names = ", ".join(k.value for k in FaultKind)
        raise argparse.ArgumentTypeError(f"unknown fault {m['kind']!r}; one of: {names}") from exc
    return ScheduledFault(int(m["agv"]), kind, float(m["at"]), float(m["dur"]) if m["dur"] else None)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="fake_agv", description=__doc__)
    p.add_argument("--count", type=int, default=5, help="number of simulated AGVs (1-50, default 5)")
    p.add_argument(
        "--listen",
        action="append",
        default=None,
        help=f"Zenoh listen endpoint (repeatable, default {DEFAULT_LISTEN})",
    )
    p.add_argument("--connect", action="append", default=[], help="Zenoh connect endpoint (repeatable)")
    p.add_argument("--scouting", action="store_true", help="enable Zenoh multicast scouting")
    p.add_argument("--graph", type=Path, help="route graph YAML (default: built-in demo hall)")
    p.add_argument("--mission", type=Path, action="append", default=[], help="mission YAML (repeatable)")
    p.add_argument("--auto-start", action="store_true", help="start each AGV's demo mission after homing")
    p.add_argument(
        "--fault",
        type=parse_fault,
        action="append",
        default=[],
        help="scheduled fault AGV:KIND@SECONDS[+DURATION] (repeatable)",
    )
    p.add_argument("--duration", type=float, default=0.0, help="stop after N seconds (0 = run until Ctrl+C)")
    p.add_argument("--status-hz", type=float, default=10.0)
    p.add_argument(
        "--journal-dir",
        type=Path,
        help="where the AGVs keep their journals (log upload / replay); default: a new temporary folder",
    )
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if not 1 <= args.count <= 50:
        raise SystemExit("--count must be 1..50")

    graph = (
        RouteGraph.from_yaml(args.graph.read_text(encoding="utf-8")) if args.graph else demo_site.demo_graph()
    )
    if args.mission:
        missions = [MissionProgram.from_yaml(m.read_text(encoding="utf-8")) for m in args.mission]
    else:
        missions = [demo_site.demo_mission(graph, i) for i in range(args.count)]
    poses = demo_site.spawn_poses(graph, args.count)
    journal_dir = args.journal_dir or Path(tempfile.mkdtemp(prefix="fcs_fake_journal_"))
    agvs = build_fleet(
        args.count, graph, missions, poses, time.time(), demo_site.ROOM, journal_dir=journal_dir
    )
    logging.info("AGV journals in %s", journal_dir)

    settings = ZenohSettings(
        listen=args.listen or [DEFAULT_LISTEN], connect=args.connect, multicast_scouting=args.scouting
    )
    fleet = FakeFleet(agvs, settings, FleetRates(status_hz=args.status_hz), args.fault)
    fleet.start()
    logging.info(
        "listening on %s; %d AGVs; graph %s v%d", settings.listen, args.count, graph.graph_id, graph.version
    )

    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    if args.auto_start:
        threading.Thread(target=_auto_start, args=(fleet, missions, stop), daemon=True).start()
    try:
        stop.wait(args.duration if args.duration > 0 else None)
    finally:
        fleet.stop()
    return 0


def _auto_start(fleet: FakeFleet, missions: list[MissionProgram], stop: threading.Event) -> None:
    from fleet_api.models import AgvState, CommandName, CommandRequest, Role

    pending = set(fleet.io)
    while pending and not stop.is_set():
        with fleet.lock:
            for agv_id in list(pending):
                agv = fleet.io[agv_id].agv
                if agv.state is AgvState.IDLE:
                    mission = missions[(agv_id - 1) % len(missions)]
                    req = CommandRequest(
                        command=CommandName.START_MISSION,
                        params={"mission_id": mission.mission_id},
                        user="fake_agv",
                        role=Role.OPERATOR,
                    )
                    reply = agv.handle_command(req, time.time())
                    logging.info("AGV %d: start %s -> %s", agv_id, mission.mission_id, reply.message)
                    pending.discard(agv_id)
        stop.wait(0.5)


if __name__ == "__main__":
    raise SystemExit(main())
