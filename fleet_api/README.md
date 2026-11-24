# fleet_api — the PC <-> AGV fleet API

**Purpose:** the single, ROS-free contract between the PC backend and the AGVs. Defines Zenoh key
expressions (`fcs/agv/<id>/...`), versioned Pydantic message schemas, and the MessagePack codec. Used by
the AGV agent's ROS bridge, `sim/fake_agv` and `server/fcs_server`. TypeScript types for the UI are
generated from these schemas.

**Spec:** `docs/fleet_api.md`

**Install / test (native Windows):**
```powershell
cd fleet_api
python -m pip install -e ".[dev]"
python -m pytest
python -m ruff check .
python -m mypy
```
