"""Regenerate the Playwright fixtures (demo hall map, route graph, missions) from fake_agv's demo site.

    .venv\\Scripts\\python.exe ui\\e2e\\make_fixtures.py
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

from fake_agv import demo_site

from seed_live import hall_png  # same map as the live-test seed (walls + racks)

OUT = Path(__file__).with_name("fixtures")


def main() -> None:
    OUT.mkdir(exist_ok=True)
    graph = demo_site.demo_graph()
    png, res, ox, oy = hall_png()
    (OUT / "map.png").write_bytes(png)
    from PIL import Image
    import io

    w, h = Image.open(io.BytesIO(png)).size
    meta = {
        "map_id": graph.map_id, "version": 1, "name": "Demo hall", "resolution_m": res, "origin": {"x": ox, "y": oy, "theta": 0},
        "width": w, "height": h, "size_m": [w * res, h * res], "occupied_thresh": 0.65, "free_thresh": 0.196, "checksum": "c",
        "source_agv": None, "created_at": 1_800_000_000, "created_by": "admin", "image_bytes": len(png),
    }
    (OUT / "map_meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    (OUT / "graph.json").write_text(json.dumps(graph.model_dump(mode="json", by_alias=True), indent=1), encoding="utf-8")
    missions = [demo_site.demo_mission(graph, i).model_dump(mode="json", by_alias=True) for i in range(3)]
    (OUT / "missions.json").write_text(json.dumps(missions, indent=1), encoding="utf-8")
    poses = demo_site.spawn_poses(graph, 10)
    (OUT / "poses.json").write_text(json.dumps(poses), encoding="utf-8")
    print("fixtures written:", base64.b64encode(png[:8]).decode(), len(png), "bytes PNG")


if __name__ == "__main__":
    main()
