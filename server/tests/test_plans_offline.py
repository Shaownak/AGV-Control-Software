"""Maps / route graphs / missions on the PC without AGVs."""

from __future__ import annotations

import base64
import io

from fake_agv import demo_site
from fastapi.testclient import TestClient
from PIL import Image

from .conftest import ADMIN_PASSWORD, add_user, login


def png_b64(width: int = 100, height: int = 60, mode: str = "RGB") -> str:
    img = Image.new(mode, (width, height), "white")
    for x in range(width):  # black wall on the top row
        img.putpixel((x, 0), (0, 0, 0) if mode == "RGB" else 0)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def test_import_map_normalizes_and_versions(offline_client: TestClient) -> None:
    admin = login(offline_client, "admin", ADMIN_PASSWORD)
    op = add_user(offline_client, admin, "olga", "operator")
    body = {
        "map_id": "test_map",
        "resolution_m": 0.1,
        "origin_x": -1.0,
        "origin_y": -2.0,
        "image_base64": png_b64(),
    }
    assert offline_client.post("/api/v1/maps/import", headers=op, json=body).status_code == 403
    r = offline_client.post("/api/v1/maps/import", headers=admin, json=body)
    assert r.status_code == 201, r.text
    meta = r.json()
    assert (meta["width"], meta["height"], meta["version"]) == (100, 60, 1)
    assert meta["size_m"] == [10.0, 6.0]
    img = offline_client.get("/api/v1/maps/test_map/image", headers=op)
    assert img.headers["content-type"] == "image/png"
    with Image.open(io.BytesIO(img.content)) as decoded:
        assert decoded.mode == "L" and decoded.size == (100, 60)  # converted to 8-bit grayscale
    assert offline_client.post("/api/v1/maps/import", headers=admin, json=body).json()["version"] == 2
    assert [
        v["version"] for v in offline_client.get("/api/v1/maps/test_map/versions", headers=op).json()
    ] == [1, 2]
    assert offline_client.get("/api/v1/maps", headers=op).json()[0]["version"] == 2


def test_import_map_rejects_bad_input(offline_client: TestClient) -> None:
    admin = login(offline_client, "admin", ADMIN_PASSWORD)
    bad = {"map_id": "m", "resolution_m": 0.05, "image_base64": "not base64!!"}
    assert offline_client.post("/api/v1/maps/import", headers=admin, json=bad).status_code == 400
    not_image = {"map_id": "m", "resolution_m": 0.05, "image_base64": base64.b64encode(b"hello").decode()}
    assert offline_client.post("/api/v1/maps/import", headers=admin, json=not_image).status_code == 400
    bad_res = {"map_id": "m", "resolution_m": 5.0, "image_base64": png_b64()}
    assert offline_client.post("/api/v1/maps/import", headers=admin, json=bad_res).status_code == 400
    assert offline_client.get("/api/v1/maps/none/image", headers=admin).status_code == 404


def test_route_graph_versions_and_conflicts(offline_client: TestClient) -> None:
    admin = login(offline_client, "admin", ADMIN_PASSWORD)
    doc = demo_site.demo_graph().to_doc()
    r = offline_client.post("/api/v1/route-graphs/validate", headers=admin, json={"doc": doc})
    assert r.json()["ok"] is True
    assert any("not found on the PC" in w for w in r.json()["warnings"])  # map not stored -> check skipped
    r = offline_client.put(
        "/api/v1/route-graphs/demo_hall", headers=admin, json={"doc": doc, "base_version": 0}
    )
    assert r.status_code == 200 and r.json()["version"] == 1
    r = offline_client.put(
        "/api/v1/route-graphs/demo_hall", headers=admin, json={"doc": doc, "base_version": 0}
    )
    assert r.status_code == 409
    r = offline_client.put(
        "/api/v1/route-graphs/demo_hall", headers=admin, json={"doc": doc, "base_version": 1}
    )
    assert r.json()["version"] == 2
    stored = offline_client.get("/api/v1/route-graphs/demo_hall", headers=admin).json()
    assert stored["version"] == 2 and len(stored["checksum"]) == 64
    assert (
        offline_client.get("/api/v1/route-graphs/demo_hall?version=1", headers=admin).json()["version"] == 1
    )
    assert (
        offline_client.put("/api/v1/route-graphs/other", headers=admin, json={"doc": doc}).status_code == 400
    )
    broken = dict(doc, lanes=[dict(doc["lanes"][0], speed_limit=3.0)])
    assert (
        offline_client.put("/api/v1/route-graphs/demo_hall", headers=admin, json={"doc": broken}).status_code
        == 422
    )
    assert offline_client.delete("/api/v1/route-graphs/demo_hall", headers=admin).status_code == 204
    assert offline_client.get("/api/v1/route-graphs/demo_hall", headers=admin).status_code == 404


def test_mission_needs_its_route_graph(offline_client: TestClient) -> None:
    admin = login(offline_client, "admin", ADMIN_PASSWORD)
    graph = demo_site.demo_graph()
    mission = demo_site.demo_mission(graph, 0).to_doc()
    v = offline_client.post("/api/v1/missions/validate", headers=admin, json={"doc": mission}).json()
    assert not v["ok"] and "not found" in v["errors"][0]
    offline_client.put("/api/v1/route-graphs/demo_hall", headers=admin, json={"doc": graph.to_doc()})
    v = offline_client.post("/api/v1/missions/validate", headers=admin, json={"doc": mission}).json()
    assert v["ok"], v
    bad = dict(mission, steps=[{"type": "go_to", "target": "NOWHERE"}])
    v = offline_client.post("/api/v1/missions/validate", headers=admin, json={"doc": bad}).json()
    assert not v["ok"] and "NOWHERE" in v["errors"][0]
    # Drafts may be saved even when invalid; publishing refuses them.
    r = offline_client.put("/api/v1/missions/demo_loop_1", headers=admin, json={"doc": bad})
    assert r.status_code == 200 and r.json()["validation"]["ok"] is False
