"""Stored calibration for the launch file (P3.6, docs/tuning.md).

The agent stores the active parameter set the PC published (config kind `params`, doc `tuning`) under
`<data_dir>/config/params/tuning.msgpack`. At start, agv.launch.py turns the values set there into URDF
arguments (LiDAR mounting, track) and base driver parameters (incl. Mega keys), so parameters that cannot change
on a running AGV apply after a restart. Only explicitly set values override the launch defaults.
"""

from __future__ import annotations

from pathlib import Path

import msgpack
from fleet_api.params import SPECS, TUNING_DOC_ID, ParamSet, ParamTarget, ros_overrides


def stored_values(data_dir: str | Path) -> dict[str, float]:
    """Values of the stored parameter set; {} when there is none or it is unreadable (defaults then apply)."""
    path = Path(data_dir) / "config" / "params" / f"{TUNING_DOC_ID}.msgpack"
    try:
        rec = msgpack.unpackb(path.read_bytes(), raw=False)
        return dict(ParamSet.model_validate(rec["body"]).values)
    except (OSError, ValueError, KeyError, TypeError, msgpack.ExtraData, msgpack.FormatError, msgpack.StackError):
        return {}


def _only_set(values: dict[str, float], target: ParamTarget) -> dict[str, float | int]:
    full = ros_overrides(values, target)
    keep = {SPECS[n].ros_name for n in values if SPECS[n].target is target}
    return {k: v for k, v in full.items() if k in keep}


def launch_overrides(values: dict[str, float]) -> tuple[dict[str, str], dict[str, float | int]]:
    """(URDF launch arguments as strings, base driver parameters) for the explicitly set values."""
    urdf = {k: repr(float(v)) for k, v in _only_set(values, ParamTarget.URDF).items()}
    base: dict[str, float | int] = dict(_only_set(values, ParamTarget.BASE))
    base.update({f"mega.{k}": int(v) for k, v in _only_set(values, ParamTarget.MEGA).items()})
    if "track_m" in urdf:
        base["track_m"] = float(urdf["track_m"])  # the base driver and the URDF must agree
    return urdf, base
