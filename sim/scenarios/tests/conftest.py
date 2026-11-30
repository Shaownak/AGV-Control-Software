"""Make the ROS-free robot packages and fcs_scenarios importable without an install (as scripts/test.ps1 does)."""

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
for p in [_ROOT / "sim" / "scenarios", *(_ROOT / "robot" / pkg for pkg in ("agv_agent", "agv_route", "agv_traffic"))]:
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
