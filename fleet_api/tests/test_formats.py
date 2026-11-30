import pytest
from pydantic import ValidationError

from fleet_api.checksum import compute_checksum
from fleet_api.formats import MissionProgram, RouteGraph

GRAPH_YAML = """
format: fcs.route_graph
format_version: 1
graph_id: hall_a
version: 7
map_id: hall_a_map
nodes:
  - {id: N1, x: 1.0, y: 2.0, type: waypoint}
  - {id: S1, x: 8.0, y: 2.0, type: station, heading: 1.5708}
  - {id: C1, x: 1.0, y: 6.0, type: charger}
  - {id: D1, x: 1.0, y: 7.0, type: dock, heading: 3.1416}
lanes:
  - {id: L1, from: N1, to: S1, width_m: 2.0, direction: two_way, passing_allowed: true, speed_limit: 0.5}
  - {id: L2, from: N1, to: C1, width_m: 1.2, direction: two_way, speed_limit: 0.3, lock_zone_id: Z1}
  - {id: L3, from: C1, to: D1, width_m: 1.2, direction: one_way, speed_limit: 0.2}
  - {id: L4, from: D1, to: N1, width_m: 1.2, direction: one_way, speed_limit: 0.2}
"""

MISSION_YAML = """
format: fcs.mission
format_version: 1
mission_id: loop_a
version: 3
name: Station loop A
route_graph_id: hall_a
steps:
  - {type: go_to, target: S1}
  - {type: wait_for_signal, target: s1_loaded, timeout_s: 600}
  - {type: go_to, target: C1, loaded_after: false}
  - {type: wait_s, value: 20}
  - {type: loop, value: 0}
rules:
  - {type: charge_below_pct, value: 25, target: D1, resume_above_pct: 80}
"""


@pytest.fixture
def graph() -> RouteGraph:
    return RouteGraph.from_yaml(GRAPH_YAML)


def test_graph_parses_and_validates(graph: RouteGraph) -> None:
    res = graph.validate_graph()
    assert res.ok, res.errors
    assert graph.lanes[0].from_node == "N1"


def test_yaml_roundtrip_keeps_aliases(graph: RouteGraph) -> None:
    text = graph.to_yaml()
    assert "from: N1" in text
    assert RouteGraph.from_yaml(text) == graph


def test_checksum(graph: RouteGraph) -> None:
    signed = graph.with_checksum()
    assert signed.checksum_ok()
    assert len(signed.checksum) == 64
    tampered = signed.model_copy(update={"version": 8})
    assert not tampered.checksum_ok()


def test_checksum_ignores_key_order() -> None:
    assert compute_checksum({"a": 1, "b": [1, 2]}) == compute_checksum({"b": [1, 2], "a": 1, "checksum": "x"})


def test_lane_limits() -> None:
    bad = GRAPH_YAML.replace("speed_limit: 0.5", "speed_limit: 0.8")
    with pytest.raises(ValidationError):
        RouteGraph.from_yaml(bad)
    with pytest.raises(ValidationError):
        RouteGraph.from_yaml(GRAPH_YAML.replace("from: N1, to: S1", "from: N1, to: N1"))


def test_unknown_node_and_duplicates(graph: RouteGraph) -> None:
    g = RouteGraph.from_yaml(GRAPH_YAML.replace("to: S1", "to: S9"))
    assert any("unknown node S9" in e for e in g.validate_graph().errors)
    g = RouteGraph.from_yaml(GRAPH_YAML.replace("id: L2", "id: L1"))
    assert any("duplicate lane ids" in e for e in g.validate_graph().errors)


def test_unreachable_station() -> None:
    # make S1 only reachable, not left: one-way into S1
    g = RouteGraph.from_yaml(
        GRAPH_YAML.replace(
            "direction: two_way, passing_allowed: true", "direction: one_way, passing_allowed: true"
        )
    )
    res = g.validate_graph()
    assert any("unreachable" in e for e in res.errors)


def test_dock_rules() -> None:
    g = RouteGraph.from_yaml(GRAPH_YAML.replace("type: dock, heading: 3.1416", "type: dock"))
    assert any("needs a heading" in e for e in g.validate_graph().errors)


def test_intersection_warning() -> None:
    extra = GRAPH_YAML + "  - {id: L5, from: N1, to: N9, width_m: 0.8, speed_limit: 0.3}\n"
    extra = extra.replace("lanes:", "  - {id: N9, x: 0.0, y: 0.0}\nlanes:")
    g = RouteGraph.from_yaml(extra)
    res = g.validate_graph()
    assert res.ok, res.errors
    assert any("0.80 m wide" in w for w in res.warnings)
    assert any("two-way lane L5" in w and "head-on" in w for w in res.warnings)


def test_mission_valid(graph: RouteGraph) -> None:
    m = MissionProgram.from_yaml(MISSION_YAML)
    assert m.validate_against(graph).ok
    assert m.steps[2].loaded_after is False
    assert m.with_checksum().checksum_ok()


def test_mission_loop_must_be_last() -> None:
    bad = MISSION_YAML.replace(
        "  - {type: wait_s, value: 20}\n  - {type: loop, value: 0}",
        "  - {type: loop, value: 0}\n  - {type: wait_s, value: 20}",
    )
    with pytest.raises(ValidationError):
        MissionProgram.from_yaml(bad)


def test_mission_bad_targets(graph: RouteGraph) -> None:
    text = MISSION_YAML.replace("target: S1}", "target: S7}").replace("target: D1", "target: S1")
    m = MissionProgram.from_yaml(text)
    errors = m.validate_against(graph).errors
    assert any("unknown node S7" in e for e in errors)
    assert any("not a charger or dock" in e for e in errors)


def test_mission_rule_hysteresis() -> None:
    with pytest.raises(ValidationError):
        MissionProgram.from_yaml(MISSION_YAML.replace("resume_above_pct: 80", "resume_above_pct: 20"))
