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
