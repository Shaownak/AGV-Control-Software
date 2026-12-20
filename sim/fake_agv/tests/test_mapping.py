import io
from typing import Any

import pytest
from fleet_api.maps import MapDoc
from fleet_api.models import CommandName, CommandRequest, ConfigKind, ConfigOp, ConfigRequest, Role
from PIL import Image

from fake_agv import demo_site
from fake_agv.mapping import FREE, OCCUPIED, generate_map
from fake_agv.sim_agv import SimAgv

DT = 0.02


@pytest.fixture
def agv() -> SimAgv:
    graph = demo_site.demo_graph()
    a = SimAgv(1, "AGV-01", demo_site.spawn_poses(graph, 1)[0], 0.0, room=demo_site.ROOM)
    a.load_local(graph, [])
    t = 0.0
    for _ in range(200):
        t += DT
        a.step(DT, t)
    return a


def cmd(a: SimAgv, command: CommandName, role: Role = Role.ENGINEER, **params: Any) -> Any:
    return a.handle_command(CommandRequest(command=command, params=params, user="t", role=role), 10.0)


def cfg(a: SimAgv, **kw: Any) -> Any:
    kw.setdefault("role", Role.ENGINEER)
    return a.handle_config(ConfigRequest(**kw), 10.0)


def test_generated_map_matches_room() -> None:
    m = generate_map(demo_site.ROOM, "hall", 1)
    assert m.checksum_ok()
    xmin, ymin, xmax, ymax = m.bounds()
    assert xmin < 0 and ymin < 0 and xmax > 30 and ymax > 20
    import io

    from PIL import Image  # test-only dependency (installed with the server)

    img = Image.open(io.BytesIO(m.image_png))
    assert img.size == (m.width, m.height) and img.mode == "L"
    inside = m.world_to_pixel(15.0, 10.0)
    wall = m.world_to_pixel(0.0, 10.0)
    assert inside is not None and wall is not None
    assert img.getpixel(inside) == FREE
    assert img.getpixel(wall) == OCCUPIED


def test_mapping_start_stop_stores_map(agv: SimAgv) -> None:
    assert not cmd(agv, CommandName.STOP_MAPPING, map_id="m").ok  # not running
    assert not cmd(agv, CommandName.START_MAPPING, role=Role.OPERATOR).ok  # engineer only
    refused = cmd(agv, CommandName.START_MAPPING, auto=True)
    assert not refused.ok and "sim-serve" in refused.message and not agv.mapping  # not simulated here
    assert cmd(agv, CommandName.START_MAPPING).ok
    assert not cmd(agv, CommandName.START_MAPPING).ok  # already running
    assert not cmd(agv, CommandName.STOP_MAPPING, map_id="bad id!").ok
    r = cmd(agv, CommandName.STOP_MAPPING, map_id="hall_b", name="Hall B")
    assert r.ok and r.data["version"] == 1
    got = cfg(agv, op=ConfigOp.GET, kind=ConfigKind.MAP, doc_id="hall_b")
    m = MapDoc.model_validate(got.body)
    assert m.checksum_ok() and m.name == "Hall B" and m.version == 1
    # mapping again with the same id bumps the version
    cmd(agv, CommandName.START_MAPPING)
    assert cmd(agv, CommandName.STOP_MAPPING, map_id="hall_b").data["version"] == 2


def test_map_put_and_activate(agv: SimAgv) -> None:
    m = generate_map(demo_site.ROOM, "uploaded", 3)
    assert cfg(agv, op=ConfigOp.PUT, kind=ConfigKind.MAP, body=m.to_wire()).ok
    tampered = dict(m.to_wire(), version=4)
    r = cfg(agv, op=ConfigOp.PUT, kind=ConfigKind.MAP, body=tampered)
    assert not r.ok and "CHECKSUM" in r.message
    assert cfg(agv, op=ConfigOp.ACTIVATE, kind=ConfigKind.MAP, doc_id="uploaded").ok
    assert agv.status().map_id == "uploaded"
    lst = cfg(agv, op=ConfigOp.LIST, kind=ConfigKind.MAP)
    assert [(i.doc_id, i.version, i.active) for i in lst.items] == [("uploaded", 3, True)]
    assert not cfg(agv, op=ConfigOp.ACTIVATE, kind=ConfigKind.MAP, doc_id="nope").ok


def test_rejected_rollback_does_not_activate(agv: SimAgv) -> None:
    """Regression: an older graph without force used to be activated before the version check."""
    graph = demo_site.demo_graph()
    v5 = graph.model_copy(update={"version": 5}).with_checksum()
    assert cfg(agv, op=ConfigOp.PUT, kind=ConfigKind.ROUTE_GRAPH, body=v5.to_doc()).ok
    assert agv.graph is not None and agv.graph.version == 5
    v2 = graph.model_copy(update={"version": 2}).with_checksum()
    r = cfg(agv, op=ConfigOp.PUT, kind=ConfigKind.ROUTE_GRAPH, body=v2.to_doc())
    assert not r.ok
    assert agv.graph.version == 5  # still the newer graph


def test_live_map_uncovers_the_hall_around_the_driven_path(agv: SimAgv) -> None:
    assert agv.live_map() is None
    cmd(agv, CommandName.START_MAPPING)
    first = agv.live_map()
    assert first is not None and agv.status().mapping
    with Image.open(io.BytesIO(first.image_png)) as img:
        assert img.size == (first.width, first.height)
        free1 = img.histogram()[FREE]
    agv.x += 4.0
    second = agv.live_map()
    assert second is not None
    with Image.open(io.BytesIO(second.image_png)) as img:
        assert img.histogram()[FREE] > free1 > 0
    cmd(agv, CommandName.STOP_MAPPING, map_id="done")
    assert agv.live_map() is None and not agv.status().mapping
