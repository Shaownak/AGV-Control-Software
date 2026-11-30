"""Persistent configuration store on the AGV (maps, route graphs, missions, params, ...).

The AGV keeps working with the PC off, so everything the PC publishes is written to disk (default
`/data/config`, the Pi's /var/lib/fcs). Layout: `<root>/<kind>/<doc_id>.msgpack` holding
{"version", "checksum", "body"}; `<root>/active.json` maps kind -> active doc_id. Writes are atomic
(temp file + os.replace), so a power cut never leaves a half-written document.

Document semantics (same as sim/fake_agv and docs/route_graph_format.md section 4):
- route graphs, missions and maps are validated (schema, checksum, graph rules) before anything is stored;
- a version older than the stored one is refused unless `force` (rollback);
- the site roster and the detection rules are validated (fleet_api.formats.Roster / DetectionRules, doc id
  `site`);
- params / detection rules are stored as opaque maps with the version the PC gives.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import msgpack
from fleet_api.formats import (
    DETECTION_RULES_DOC_ID,
    ROSTER_DOC_ID,
    DetectionRules,
    MissionProgram,
    Roster,
    RouteGraph,
)
from fleet_api.maps import MapDoc
from fleet_api.models import ConfigItem, ConfigKind
from fleet_api.params import TUNING_DOC_ID, ParamSet
from pydantic import ValidationError

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
Document = RouteGraph | MissionProgram | MapDoc | Roster | DetectionRules | ParamSet


@dataclass(frozen=True)
class StoredDoc:
    doc_id: str
    version: int
    checksum: str
    body: dict[str, Any] | bytes


def parse_document(kind: ConfigKind, body: dict[str, Any], graph: RouteGraph | None) -> tuple[str, Document | None]:
    """Validate a document without storing it. Returns (error, parsed); error is "" when valid."""
    try:
        if kind is ConfigKind.ROUTE_GRAPH:
            g = RouteGraph.model_validate(body)
            if not g.checksum_ok():
                return "ROUTE-CHECKSUM: checksum mismatch", None
            res = g.validate_graph()
            return ("; ".join(res.errors), None) if not res.ok else ("", g)
        if kind is ConfigKind.MAP:
            m = MapDoc.model_validate(body)
            return ("MAP-CHECKSUM: checksum mismatch", None) if not m.checksum_ok() else ("", m)
        if kind is ConfigKind.MISSION:
            p = MissionProgram.model_validate(body)
            if not p.checksum_ok():
                return "MISSION-CHECKSUM: checksum mismatch", None
            if graph is not None:
                mres = p.validate_against(graph)
                if not mres.ok:
                    return "; ".join(mres.errors), None
            return "", p
        if kind is ConfigKind.ROSTER:
            return "", Roster.model_validate(body)
        if kind is ConfigKind.DETECTION_RULES:
            return "", DetectionRules.model_validate(body)
        if kind is ConfigKind.PARAMS:
            return "", ParamSet.model_validate(body)
    except ValidationError as exc:
        return f"invalid {kind.value}: {exc.error_count()} error(s): {exc.errors()[0]['msg']}", None
    return f"{kind.value} documents are not parsed", None


def identity(doc: Document) -> tuple[str, int, str]:
    if isinstance(doc, RouteGraph):
        return doc.graph_id, doc.version, doc.checksum
    if isinstance(doc, MissionProgram):
        return doc.mission_id, doc.version, doc.checksum
    if isinstance(doc, Roster):
        return ROSTER_DOC_ID, doc.roster_version, ""
    if isinstance(doc, DetectionRules):
        return DETECTION_RULES_DOC_ID, doc.version, ""
    if isinstance(doc, ParamSet):
        return TUNING_DOC_ID, doc.params_version, ""
    return doc.map_id, doc.version, doc.checksum


class ConfigStore:
    PARSED_KINDS = (ConfigKind.ROUTE_GRAPH, ConfigKind.MISSION, ConfigKind.MAP, ConfigKind.ROSTER,
                    ConfigKind.DETECTION_RULES, ConfigKind.PARAMS)

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._docs: dict[ConfigKind, dict[str, StoredDoc]] = {k: {} for k in ConfigKind}
        self._active: dict[str, str] = {}
        self.load_errors: list[str] = []
        self._load()

    # ---- persistence ------------------------------------------------------------------------------
    def _path(self, kind: ConfigKind, doc_id: str) -> Path:
        return self.root / kind.value / f"{doc_id}.msgpack"

    @staticmethod
    def _atomic_write(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp_")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def _load(self) -> None:
        for kind in ConfigKind:
            folder = self.root / kind.value
            if not folder.is_dir():
                continue
            for f in sorted(folder.glob("*.msgpack")):
                try:
                    rec = msgpack.unpackb(f.read_bytes(), raw=False)
                    self._docs[kind][f.stem] = StoredDoc(f.stem, int(rec["version"]), str(rec.get("checksum", "")),
                                                         rec["body"])
                except (ValueError, KeyError, TypeError, msgpack.ExtraData) as exc:
                    self.load_errors.append(f"{f}: {exc}")
        active = self.root / "active.json"
        if active.is_file():
            try:
                data = json.loads(active.read_text(encoding="utf-8"))
                self._active = {k: v for k, v in data.items() if isinstance(v, str)}
            except (ValueError, AttributeError) as exc:
                self.load_errors.append(f"{active}: {exc}")

    # ---- queries ----------------------------------------------------------------------------------
    def items(self, kind: ConfigKind) -> list[ConfigItem]:
        return [ConfigItem(doc_id=d.doc_id, version=d.version, checksum=d.checksum,
                           active=self._active.get(kind.value) == d.doc_id)
                for d in sorted(self._docs[kind].values(), key=lambda d: d.doc_id)]

    def get(self, kind: ConfigKind, doc_id: str) -> StoredDoc | None:
        return self._docs[kind].get(doc_id)

    def active_id(self, kind: ConfigKind) -> str:
        return self._active.get(kind.value, "")

    def all(self, kind: ConfigKind) -> list[StoredDoc]:
        return list(self._docs[kind].values())

    # ---- changes ----------------------------------------------------------------------------------
    def put(self, kind: ConfigKind, doc_id: str, version: int, body: dict[str, Any] | bytes, checksum: str = "",
            force: bool = False) -> tuple[bool, str]:
        if not _ID_RE.match(doc_id):
            return False, f"invalid doc_id {doc_id!r} (letters, digits, _ or -, at most 64)"
        current = self._docs[kind].get(doc_id)
        if current is not None and version < current.version and not force:
            return False, f"version {version} is older than stored {current.version}; use force to roll back"
        rec = msgpack.packb({"version": version, "checksum": checksum, "body": body}, use_bin_type=True)
        self._atomic_write(self._path(kind, doc_id), rec)
        self._docs[kind][doc_id] = StoredDoc(doc_id, version, checksum, body)
        return True, "stored"

    def set_active(self, kind: ConfigKind, doc_id: str) -> None:
        if doc_id not in self._docs[kind]:
            raise KeyError(f"no {kind.value} {doc_id!r} stored")
        self._active[kind.value] = doc_id
        self._atomic_write(self.root / "active.json", json.dumps(self._active, indent=1).encode())

    def next_version(self, kind: ConfigKind, doc_id: str) -> int:
        current = self._docs[kind].get(doc_id)
        return current.version + 1 if current else 1
