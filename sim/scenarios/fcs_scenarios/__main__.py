"""Run the P3.7 traffic scenarios and the P4.1 failure-injection scenarios from the command line.

    python -m fcs_scenarios all            # every traffic scenario, one line each, exit 1 on a failed check
    python -m fcs_scenarios faults         # every failure-injection scenario
    python -m fcs_scenarios pi-reboot      # one scenario by name
    python -m fcs_scenarios soak --hours 8 # 3 AGVs on mission loops, no PC (Phase 3 acceptance)
"""

from __future__ import annotations

import argparse
import sys

from . import scenarios as sc
from .checks import CHECKS, check_soak
from .faults import FAULT_CHECKS


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="fcs_scenarios", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenario", choices=[*CHECKS, *FAULT_CHECKS, "all", "faults", "soak"])
    ap.add_argument("--hours", type=float, default=8.0, help="soak length in simulated hours (default 8)")
    ap.add_argument("--loss", type=float, default=0.0, help="peer message loss probability 0..1 (default 0)")
    args = ap.parse_args(argv)
    params = sc.WorldParams(message_loss=args.loss)
    failed = 0
    if args.scenario == "soak":
        res = sc.soak(args.hours, params, progress=lambda s: print(f"  {s / 3600:.2f} h", flush=True))
        problems = check_soak(res)
        print(res.summary())
        failed += bool(problems)
        for p in problems:
            print("  FAIL:", p)
    else:
        table = {**CHECKS, **FAULT_CHECKS}
        names = {"all": list(CHECKS), "faults": list(FAULT_CHECKS)}.get(args.scenario, [args.scenario])
        for name in names:
            run, check = table[name]
            res = run(params)
            problems = check(res)
            print(("FAIL " if problems else "ok   ") + res.summary())
            for p in problems:
                print("  FAIL:", p)
            failed += bool(problems)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
