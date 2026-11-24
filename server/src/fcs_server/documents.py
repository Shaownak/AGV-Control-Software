"""Versioned maps, route graphs and missions on the PC, validation, and publishing to AGVs.

The PC owns the version numbers: every save creates version latest+1 and recomputes the checksum.
AGVs store what they are sent and refuse older versions unless `force` is set (route_graph_format.md §4).
"""

from __future__ import annotations

import io
import logging
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from fleet_api.formats import MissionProgram, RouteGraph, ValidationResult
from fleet_api.maps import MapDoc
from fleet_api.models import ConfigKind, ConfigOp, ConfigReply, ConfigRequest, Pose2D
from PIL import Image, UnidentifiedImageError
from sqlalchemy import delete, func, select

from .db import Database, DocVersion, MapVersion, Publication
from .fleet import FleetLink
from .security import Principal

log = logging.getLogger(__name__)

PUBLISH_WORKERS = 16
MAX_PIXELS = 25_000_000


class DocKind(StrEnum):
    ROUTE_GRAPH = "route_graph"
    MISSION = "mission"

    @property
    def config_kind(self) -> ConfigKind:
        return ConfigKind.ROUTE_GRAPH if self is DocKind.ROUTE_GRAPH else ConfigKind.MISSION


class DocumentError(ValueError):
    """Invalid document or image (-> HTTP 400/422)."""


class VersionConflictError(Exception):
    def __init__(self, latest: int) -> None:
        super().__init__(f"latest version is {latest}")
        self.latest = latest


# ------------------------------------------------------------------ maps


def normalize_map_image(png: bytes) -> tuple[bytes, int, int]:
    """Decode any image Pillow reads, convert to 8-bit grayscale PNG. Returns (png, width, height)."""
    try:
        with Image.open(io.BytesIO(png)) as img:
            if img.width * img.height > MAX_PIXELS:
                raise DocumentError(f"map image too large ({img.width}x{img.height})")
            gray = img.convert("L")
            out = io.BytesIO()
            gray.save(out, format="PNG", optimize=True)
            return out.getvalue(), gray.width, gray.height
    except (UnidentifiedImageError, OSError) as exc:
        raise DocumentError(f"not a readable image: {exc}") from exc


_PIXEL_CACHE: OrderedDict[str, tuple[int, bytes]] = OrderedDict()
_PIXEL_CACHE_SIZE = 8
_PIXEL_LOCK = threading.Lock()


def _pixels(checksum: str, png: bytes) -> tuple[int, bytes]:
    """Grayscale pixel buffer of a map image (row 0 at the top), cached by checksum."""
    with _PIXEL_LOCK:
        hit = _PIXEL_CACHE.get(checksum)
        if hit is not None:
            _PIXEL_CACHE.move_to_end(checksum)
            return hit
    with Image.open(io.BytesIO(png)) as img:
        gray = img.convert("L")
        value = (gray.width, gray.tobytes())
    with _PIXEL_LOCK:
        _PIXEL_CACHE[checksum] = value
        while len(_PIXEL_CACHE) > _PIXEL_CACHE_SIZE:
            _PIXEL_CACHE.popitem(last=False)
    return value


@dataclass(frozen=True)
class CellCheck:
    ok: bool
    reason: str = ""
    occupancy: float | None = None


def check_free(m: MapDoc, x: float, y: float) -> CellCheck:
    pix = m.world_to_pixel(x, y)
    if pix is None:
        return CellCheck(False, "outside the map")
    width, buf = _pixels(m.checksum, m.image_png)
    col, row = pix
    occ = m.occupancy_of(buf[row * width + col])
    if occ >= m.free_thresh:
        kind = "occupied" if occ > m.occupied_thresh else "unknown"
        return CellCheck(False, f"{kind} cell (occupancy {occ:.2f})", occ)
    return CellCheck(True, "", occ)


def _map_from_row(r: MapVersion) -> MapDoc:
    return MapDoc(
        map_id=r.map_id,
        version=r.version,
        name=r.name,
        resolution_m=r.resolution_m,
        origin=Pose2D(x=r.origin_x, y=r.origin_y),
        width=r.width,
        height=r.height,
        occupied_thresh=r.occupied_thresh,
        free_thresh=r.free_thresh,
        image_png=r.image_png,
        checksum=r.checksum,
    )


def map_meta(r: MapVersion) -> dict[str, Any]:
    return {
        "map_id": r.map_id,
        "version": r.version,
        "name": r.name,
        "resolution_m": r.resolution_m,
        "origin": {"x": r.origin_x, "y": r.origin_y, "theta": 0.0},
        "width": r.width,
        "height": r.height,
        "size_m": [r.width * r.resolution_m, r.height * r.resolution_m],
        "occupied_thresh": r.occupied_thresh,
        "free_thresh": r.free_thresh,
        "checksum": r.checksum,
        "source_agv": r.source_agv,
        "created_at": r.created_at,
        "created_by": r.created_by,
        "image_bytes": len(r.image_png),
    }


class MapStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    def save(self, doc: MapDoc, user: str, source_agv: int | None = None) -> MapDoc:
        png, width, height = normalize_map_image(doc.image_png)
        if (width, height) != (doc.width, doc.height):
            raise DocumentError(f"image is {width}x{height} px but the map says {doc.width}x{doc.height}")
        with self.db.session() as s:
            latest = (
                s.scalar(select(func.max(MapVersion.version)).where(MapVersion.map_id == doc.map_id)) or 0
            )
            stored = doc.model_copy(update={"version": latest + 1, "image_png": png}).with_checksum()
            s.add(
                MapVersion(
                    map_id=stored.map_id,
                    version=stored.version,
                    name=stored.name,
                    resolution_m=stored.resolution_m,
                    origin_x=stored.origin.x,
                    origin_y=stored.origin.y,
                    width=stored.width,
                    height=stored.height,
                    occupied_thresh=stored.occupied_thresh,
                    free_thresh=stored.free_thresh,
                    image_png=stored.image_png,
                    checksum=stored.checksum,
                    source_agv=source_agv,
                    created_at=time.time(),
                    created_by=user,
                )
            )
        return stored

    def _row(self, map_id: str, version: int | None) -> MapVersion | None:
        with self.db.session() as s:
            q = select(MapVersion).where(MapVersion.map_id == map_id)
            q = q.where(MapVersion.version == version) if version else q.order_by(MapVersion.version.desc())
            return s.scalars(q.limit(1)).first()

    def get(self, map_id: str, version: int | None = None) -> MapDoc | None:
        r = self._row(map_id, version)
        return None if r is None else _map_from_row(r)

    def meta(self, map_id: str, version: int | None = None) -> dict[str, Any] | None:
        r = self._row(map_id, version)
        return None if r is None else map_meta(r)

    def list_latest(self) -> list[dict[str, Any]]:
        with self.db.session() as s:
            latest = (
                select(MapVersion.map_id, func.max(MapVersion.version).label("v"))
                .group_by(MapVersion.map_id)
                .subquery()
            )
            rows = s.scalars(
                select(MapVersion)
                .join(latest, (MapVersion.map_id == latest.c.map_id) & (MapVersion.version == latest.c.v))
                .order_by(MapVersion.map_id)
            )
            return [map_meta(r) for r in rows]

    def versions(self, map_id: str) -> list[dict[str, Any]]:
        with self.db.session() as s:
            rows = s.scalars(
                select(MapVersion).where(MapVersion.map_id == map_id).order_by(MapVersion.version)
            )
            return [map_meta(r) for r in rows]

    def delete(self, map_id: str) -> int:
        with self.db.session() as s:
            n = s.scalar(select(func.count()).select_from(MapVersion).where(MapVersion.map_id == map_id)) or 0
            s.execute(delete(MapVersion).where(MapVersion.map_id == map_id))
            return n


# ------------------------------------------------------------------ route graphs and missions


@dataclass
class Validation:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def extend(self, res: ValidationResult) -> None:
        self.errors += res.errors
        self.warnings += res.warnings


class DocStore:
    def __init__(self, db: Database, maps: MapStore) -> None:
        self.db = db
        self.maps = maps

    @staticmethod
    def parse(kind: DocKind, body: dict[str, Any]) -> RouteGraph | MissionProgram:
        try:
            if kind is DocKind.ROUTE_GRAPH:
                return RouteGraph.model_validate(body)
            return MissionProgram.model_validate(body)
        except ValueError as exc:
            raise DocumentError(str(exc)) from exc

    @staticmethod
    def doc_id(doc: RouteGraph | MissionProgram) -> str:
        return doc.graph_id if isinstance(doc, RouteGraph) else doc.mission_id

    def validate(self, doc: RouteGraph | MissionProgram) -> Validation:
        v = Validation()
        if isinstance(doc, RouteGraph):
            v.extend(doc.validate_graph())
            if not doc.map_id:
                v.warnings.append("no map_id: free-space check skipped")
            else:
                m = self.maps.get(doc.map_id)
                if m is None:
                    v.warnings.append(f"map {doc.map_id} not found on the PC: free-space check skipped")
                else:
                    for n in doc.nodes:
                        cell = check_free(m, n.x, n.y)
                        if not cell.ok:
                            v.errors.append(f"node {n.id} at ({n.x:.2f}, {n.y:.2f}): {cell.reason}")
        else:
            graph = self.latest_doc(DocKind.ROUTE_GRAPH, doc.route_graph_id) if doc.route_graph_id else None
            if graph is None:
                v.errors.append(f"route graph {doc.route_graph_id or '(none)'} not found on the PC")
            else:
                assert isinstance(graph, RouteGraph)
                v.extend(doc.validate_against(graph))
        return v

    def save(
        self, kind: DocKind, doc: RouteGraph | MissionProgram, user: str, base_version: int | None
    ) -> RouteGraph | MissionProgram:
        doc_id = self.doc_id(doc)
        with self.db.session() as s:
            latest = (
                s.scalar(
                    select(func.max(DocVersion.version)).where(
                        DocVersion.kind == kind.value, DocVersion.doc_id == doc_id
                    )
                )
                or 0
            )
            if base_version is not None and base_version != latest:
                raise VersionConflictError(latest)
            stored = doc.model_copy(update={"version": latest + 1}).with_checksum()
            ref = stored.map_id if isinstance(stored, RouteGraph) else stored.route_graph_id
            s.add(
                DocVersion(
                    kind=kind.value,
                    doc_id=doc_id,
                    version=stored.version,
                    ref_id=ref,
                    doc=stored.to_doc(),
                    checksum=stored.checksum,
                    created_at=time.time(),
                    created_by=user,
                )
            )
        return stored

    def _row(self, kind: DocKind, doc_id: str, version: int | None) -> DocVersion | None:
        with self.db.session() as s:
            q = select(DocVersion).where(DocVersion.kind == kind.value, DocVersion.doc_id == doc_id)
            q = q.where(DocVersion.version == version) if version else q.order_by(DocVersion.version.desc())
            return s.scalars(q.limit(1)).first()

    def latest_doc(
        self, kind: DocKind, doc_id: str, version: int | None = None
    ) -> RouteGraph | MissionProgram | None:
        r = self._row(kind, doc_id, version)
        return None if r is None else self.parse(kind, r.doc)

    def info(self, r: DocVersion) -> dict[str, Any]:
        return {
            "doc_id": r.doc_id,
            "version": r.version,
            "ref_id": r.ref_id,
            "checksum": r.checksum,
            "created_at": r.created_at,
            "created_by": r.created_by,
        }

    def list_latest(self, kind: DocKind) -> list[dict[str, Any]]:
        with self.db.session() as s:
            latest = (
                select(DocVersion.doc_id, func.max(DocVersion.version).label("v"))
                .where(DocVersion.kind == kind.value)
                .group_by(DocVersion.doc_id)
                .subquery()
            )
            rows = s.scalars(
                select(DocVersion)
                .join(latest, (DocVersion.doc_id == latest.c.doc_id) & (DocVersion.version == latest.c.v))
                .where(DocVersion.kind == kind.value)
                .order_by(DocVersion.doc_id)
            )
            return [self.info(r) for r in rows]

    def versions(self, kind: DocKind, doc_id: str) -> list[dict[str, Any]]:
        with self.db.session() as s:
            rows = s.scalars(
                select(DocVersion)
                .where(DocVersion.kind == kind.value, DocVersion.doc_id == doc_id)
                .order_by(DocVersion.version)
            )
            return [self.info(r) for r in rows]

    def delete(self, kind: DocKind, doc_id: str) -> int:
        cond = (DocVersion.kind == kind.value) & (DocVersion.doc_id == doc_id)
        with self.db.session() as s:
            n = s.scalar(select(func.count()).select_from(DocVersion).where(cond)) or 0
            s.execute(delete(DocVersion).where(cond))
            return n


# ------------------------------------------------------------------ publishing


@dataclass
class PublishResult:
    ok: bool
    message: str
    version: int = 0
    activated: bool | None = None


def publish(
    fleet: FleetLink,
    db: Database,
    p: Principal,
    kind: ConfigKind,
    doc_id: str,
    version: int,
    body: dict[str, Any],
    agv_ids: list[int],
    force: bool = False,
    activate: bool = False,
) -> dict[int, PublishResult]:
    """PUT the document on every AGV in parallel (optionally ACTIVATE it) and log each answer."""

    def one(agv_id: int) -> PublishResult:
        req = ConfigRequest(
            op=ConfigOp.PUT,
            kind=kind,
            doc_id=doc_id,
            version=version,
            force=force,
            body=body,
            user=p.username,
            role=p.role,
        )
        reply: ConfigReply | None = fleet.config(agv_id, req)
        if reply is None:
            return PublishResult(False, "AGV did not answer")
        res = PublishResult(reply.ok, reply.message, reply.version)
        if reply.ok and activate:
            act = fleet.config(
                agv_id,
                ConfigRequest(op=ConfigOp.ACTIVATE, kind=kind, doc_id=doc_id, user=p.username, role=p.role),
            )
            res.activated = bool(act and act.ok)
            if not res.activated:
                res.ok = False
                res.message = f"stored but not activated: {act.message if act else 'no answer'}"
        return res

    with ThreadPoolExecutor(max_workers=min(PUBLISH_WORKERS, max(1, len(agv_ids)))) as pool:
        results = dict(zip(agv_ids, pool.map(one, agv_ids), strict=True))
    with db.session() as s:
        for agv_id, r in results.items():
            s.add(
                Publication(
                    ts=time.time(),
                    user=p.username,
                    agv_id=agv_id,
                    kind=kind.value,
                    doc_id=doc_id,
                    version=version,
                    ok=r.ok,
                    message=r.message,
                )
            )
    return results
