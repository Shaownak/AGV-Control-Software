"""Seed the isolated live-test backend (ui/e2e/live-backend.ps1) with the demo hall.

Test data only, for the UI's live checks against fake_agv: the occupancy map of the demo hall (walls plus a few
storage racks inside the loop road, which the fake AGVs never drive into), the demo route graph and a roster.

    .venv\\Scripts\\python.exe ui\\e2e\\seed_live.py [--count 10]
"""

from __future__ import annotations

import argparse
import base64
import json
import urllib.request
from pathlib import Path

from fake_agv import demo_site
from fake_agv.mapping import generate_map
from fleet_api.maps import encode_gray_png

API = "http://127.0.0.1:8470/api/v1"
FIXTURE = Path(__file__).with_name("live.fixture.json")
# Racks (x0, y0, x1, y1 in metres) inside the loop road (lanes at x 4/26, y 4/16, 2 m wide).
RACKS = [(7.0, 7.0, 13.0, 8.2), (17.0, 7.0, 23.0, 8.2), (7.0, 11.8, 13.0, 13.0), (17.0, 11.8, 23.0, 13.0), (14.2, 9.2, 15.8, 10.8)]
OCCUPIED = 0


def call(method: str, path: str, token: str | None = None, body: object | None = None) -> object:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else None


def hall_png() -> tuple[bytes, float, float, float]:
    graph = demo_site.demo_graph()
    doc = generate_map(demo_site.ROOM, graph.map_id, 1, "Demo hall")
    from PIL import Image  # backend dependency, present in the repo venv
    import io

    img = Image.open(io.BytesIO(doc.image_png)).convert("L")
    px = img.load()
    assert px is not None
    res, ox, oy = doc.resolution_m, doc.origin.x, doc.origin.y
    for x0, y0, x1, y1 in RACKS:
        for col in range(int((x0 - ox) / res), int((x1 - ox) / res)):
            for row_y in range(int((y0 - oy) / res), int((y1 - oy) / res)):
                px[col, doc.height - 1 - row_y] = OCCUPIED
    pixels = img.tobytes()
    return encode_gray_png(doc.width, doc.height, pixels), res, ox, oy


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=10)
    args = ap.parse_args()
    fx = json.loads(FIXTURE.read_text(encoding="utf-8"))
    tok = call("POST", "/auth/login", body={"username": fx["username"], "password": fx["password"]})
    token = tok["access_token"]  # type: ignore[index]
    graph = demo_site.demo_graph()
    png, res, ox, oy = hall_png()
    call("POST", "/maps/import", token, {
        "map_id": graph.map_id, "name": "Demo hall", "resolution_m": res, "origin_x": ox, "origin_y": oy,
        "image_base64": base64.b64encode(png).decode(),
    })
    call("PUT", f"/route-graphs/{graph.graph_id}", token, {"doc": graph.model_dump(mode="json")})
    for i in range(args.count):
        m = demo_site.demo_mission(graph, i)
        call("PUT", f"/missions/{m.mission_id}", token, {"doc": m.model_dump(mode="json")})
    call("PUT", "/fleet/roster", token, {"agv_ids": list(range(1, args.count + 1)), "out_of_service": []})
    print(f"seeded map {graph.map_id}, route graph {graph.graph_id}, {args.count} missions, roster 1..{args.count}")


if __name__ == "__main__":
    main()
