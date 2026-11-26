"""Prepare a simulated AGV's data directory as if the site had been mapped earlier (sim only).

Stores the world (rasterized to a map) as the active map in the agent's config store and the start pose as the
agent's last saved pose, so the AGV boots straight into localization on a map shared by all simulated AGVs.
  ros2 run agv_bringup seed_sim --data /tmp/agv2 --world worlds/hall.yaml --map-id hall --pose 3 5 0
Existing data is kept (the map is only written when the store has none), so restarts resume where they were.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from fleet_api.models import ConfigKind

from agv_agent.config_store import ConfigStore
from agv_agent.maps import grid_to_mapdoc

from .world2d import World, rasterize


def seed(data_dir: Path, world_file: Path, map_id: str, pose: tuple[float, float, float],
         resolution_m: float = 0.05) -> str:
    store = ConfigStore(data_dir / "config")
    if store.active_id(ConfigKind.MAP):
        return f"kept existing map {store.active_id(ConfigKind.MAP)}"
    world = World.load(world_file)
    w, h, ox, oy, data = rasterize(world, resolution_m)
    doc = grid_to_mapdoc(map_id, 1, f"{world.name} (simulated site)", w, h, resolution_m, ox, oy, data)
    ok, msg = store.put(ConfigKind.MAP, doc.map_id, doc.version, doc.to_wire(), doc.checksum)
    if not ok:
        raise RuntimeError(msg)
    store.set_active(ConfigKind.MAP, doc.map_id)
    state = data_dir / "state"
    state.mkdir(parents=True, exist_ok=True)
    (state / "last_pose.json").write_text(json.dumps({"map_id": map_id, "x": pose[0], "y": pose[1],
                                                      "theta": pose[2]}), encoding="utf-8")
    return f"seeded map {map_id} ({w}x{h} px) and pose {pose}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--world", type=Path, required=True)
    ap.add_argument("--map-id", default="hall")
    ap.add_argument("--pose", type=float, nargs=3, metavar=("X", "Y", "THETA"), required=True)
    args = ap.parse_args(argv)
    print(seed(args.data, args.world, args.map_id, (args.pose[0], args.pose[1], args.pose[2])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
