"""Per-AGV parameter files for the navigation stack (no ROS imports, so it is unit-tested on Windows).

The YAML files in config/ are written for one robot without a namespace:
- top-level keys are node names (`controller_server:`, `local_costmap: local_costmap:` ...);
- topics that costmap layers and the collision monitor subscribe to are written as `<robot_namespace>/scan`,
  because those subscriptions are created relative to the plugin's own node namespace.

`namespaced_params()` turns such a file into one for `/agv_<id>/`: the placeholder becomes `/agv_<id>` and the
whole document is nested under the namespace, which ROS 2 parameter files resolve like a node path.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import yaml
from fleet_api.keys import ros_namespace

PLACEHOLDER = "<robot_namespace>"
STOP_MARGIN_M = 0.05
SLOW_AHEAD_M = 0.25
SLOW_SIDE_M = 0.08
_NS_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def agv_namespace(agv_id: int) -> str:
    """ROS namespace without the leading slash, as defined by the fleet API (7 -> "agv_07")."""
    return ros_namespace(agv_id).lstrip("/")


def namespaced_params(text: str, namespace: str, overrides: Mapping[str, Mapping[str, Any]] | None = None) -> str:
    """Return a parameter file for nodes running in `/<namespace>/`.

    `overrides` maps a node name (as a top-level key of the file) to parameter values that replace the
    file's values, e.g. {"amcl": {"set_initial_pose": True}}.
    """
    ns = namespace.strip("/")
    if ns and not _NS_RE.match(ns):
        raise ValueError(f"invalid namespace {namespace!r}")
    doc = yaml.safe_load(text.replace(PLACEHOLDER, f"/{ns}" if ns else ""))
    if not isinstance(doc, dict):
        raise ValueError("parameter file must be a mapping of node names")
    for node, values in (overrides or {}).items():
        target = _node_params(doc, node)
        target.update(values)
    return yaml.safe_dump({ns: doc} if ns else doc, sort_keys=False)


def merge_params(base: str, overlay: str) -> str:
    """Parameter file `base` with the differences in `overlay`: mappings merge, None removes the key, everything else
    replaces, and so does a mapping that names another `plugin` (its parameters mean something else)."""
    doc, diff = yaml.safe_load(base), yaml.safe_load(overlay)
    if not isinstance(doc, dict) or not isinstance(diff, dict):
        raise ValueError("parameter files must be mappings of node names")
    _merge(doc, diff)
    return yaml.safe_dump(doc, sort_keys=False)


def _merge(doc: dict[str, Any], diff: Mapping[str, Any]) -> None:
    for key, value in diff.items():
        old = doc.get(key)
        if value is None:
            if key not in doc:
                raise KeyError(f"{key!r} to remove is not in the base file")
            del doc[key]
        elif isinstance(value, dict) and isinstance(old, dict) and value.get("plugin", old.get("plugin")) == old.get(
                "plugin"):
            _merge(old, value)
        else:
            doc[key] = value


def with_goal_checker(tree_xml: str, goal_checker: str) -> str:
    """Nav2's behaviour tree with the goal checker named in FollowPath: the stock trees leave it empty, which the
    controller server refuses as soon as it has more than one goal checker (nav2.yaml has two)."""
    out, n = re.subn(r"<FollowPath (?![^>]*goal_checker_id)", f'<FollowPath goal_checker_id="{goal_checker}" ',
                     tree_xml)
    if n != 1:
        raise ValueError(f"behaviour tree: expected one FollowPath without a goal checker, found {n}")
    return out


def _rectangle(half_x: float, half_y: float) -> str:
    x, y = round(half_x, 3), round(half_y, 3)
    return f"[[{x}, {y}], [{x}, {-y}], [{-x}, {-y}], [{-x}, {y}]]"


def body_overlay(length_m: float, width_m: float) -> dict[str, dict[str, Any]]:
    """Overrides (for `namespaced_params`) for a robot of another size: footprint of both costmaps."""
    if not (0.1 <= length_m <= 1.5 and 0.1 <= width_m <= 1.5):
        raise ValueError(f"body size {length_m} x {width_m} m must be within 0.1 .. 1.5 m")
    footprint = {"footprint": _rectangle(length_m / 2, width_m / 2)}
    return {"local_costmap/local_costmap": footprint, "global_costmap/global_costmap": dict(footprint)}


def zone_points(length_m: float, width_m: float) -> dict[str, str]:
    """Collision monitor zones around the body. The stop zone is tight so that the robot can still turn away from a
    wall; the approach limit and the slow zone act before it."""
    return {"StopZone": _rectangle(length_m / 2 + STOP_MARGIN_M, width_m / 2 + STOP_MARGIN_M),
            "SlowZone": _rectangle(length_m / 2 + SLOW_AHEAD_M, width_m / 2 + SLOW_SIDE_M)}


def _node_params(doc: dict[str, Any], node: str) -> dict[str, Any]:
    """`node` may be a path for nested nodes, e.g. "local_costmap/local_costmap"."""
    entry: Any = doc
    for part in node.split("/"):
        entry = entry.get(part) if isinstance(entry, dict) else None
    if not isinstance(entry, dict):
        raise KeyError(f"node {node!r} not in parameter file")
    params = entry.get("ros__parameters")
    if not isinstance(params, dict):
        raise KeyError(f"node {node!r} has no ros__parameters")
    return params


def node_params(text: str, node: str) -> dict[str, Any]:
    """Parameters of one top-level node of an un-namespaced file (for tests and tools)."""
    doc = yaml.safe_load(text.replace(PLACEHOLDER, ""))
    return _node_params(doc, node)
