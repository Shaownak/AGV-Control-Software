"""The documented commands run from the repo root (regression: the project folders `fleet_api/` and
`sim/` must not shadow the installed packages as namespace packages)."""

import subprocess
import sys
from pathlib import Path

import pytest

from fake_agv.__main__ import parse_fault
from fake_agv.sim_agv import FaultKind

REPO = Path(__file__).resolve().parents[3]


def test_imports_from_repo_root() -> None:
    code = "import fleet_api, fake_agv; from fleet_api import DecodeError; print(fleet_api.__file__)"
    out = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, check=True)
    assert "src" in out.stdout


def test_cli_runs_from_repo_root() -> None:
    out = subprocess.run(
        [sys.executable, "-m", "fake_agv", "--help"], cwd=REPO, capture_output=True, text=True, check=True
    )
    assert "--count" in out.stdout


def test_parse_fault() -> None:
    f = parse_fault("3:comm_drop@20+15")
    assert (f.agv_id, f.kind, f.at_s, f.clear_after_s) == (3, FaultKind.COMM_DROP, 20.0, 15.0)
    assert parse_fault("2:estop@5").clear_after_s is None
    for bad in ("x:estop@5", "2:nope@5", "2:estop"):
        with pytest.raises(Exception):  # noqa: B017 - argparse.ArgumentTypeError
            parse_fault(bad)
