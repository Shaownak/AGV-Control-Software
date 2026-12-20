"""Map Studio v1 backend: maps, SLAM start/stop, route graphs, missions, publishing, navigation goals, and the
site roster (the AGVs' zone-lock quorum base, docs/traffic_protocol.md section 1).

Viewing needs any role; editing, mapping and publishing need engineer (docs/backend_api.md §1).
"""

from __future__ import annotations

import base64
import binascii
import json
import math
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response, status
from fleet_api.formats import (
    DETECTION_RULES_DOC_ID,
    ROSTER_DOC_ID,
    DetectionRule,
    DetectionRules,
    Identifier,
    MissionProgram,
    Roster,
    RouteGraph,
)
from fleet_api.maps import DEFAULT_FREE_THRESH, DEFAULT_OCCUPIED_THRESH, MapDoc
from fleet_api.models import (
    CommandName,
    CommandReply,
    ConfigItem,
    ConfigKind,
    ConfigOp,
    ConfigRequest,
    LiveMapMsg,
    Pose2D,
)
from pydantic import BaseModel, Field, model_validator

from ..documents import (
    DocKind,
    DocStore,
    DocumentError,
    PublishResult,
    VersionConflictError,
    check_free,
    normalize_map_image,
    publish,
)
from ..security import Principal
from ..state import AppState
from .agvs import run_command
from .deps import EngineerDep, StateDep, UserDep

router = APIRouter()


class PublishBody(BaseModel):
    agv_ids: list[int] = Field(min_length=1)
    version: int | None = Field(default=None, ge=1)  # default: latest
    force: bool = False  # allow sending an older version (rollback)
    activate: bool = True  # maps only: make it the AGV's active map


class PublishOut(BaseModel):
    kind: str
    doc_id: str
    version: int
    results: dict[int, PublishResult]


def _known_agvs(st: AppState, agv_ids: list[int]) -> None:
    unknown = [i for i in agv_ids if not st.registry.exists(i)]
    if unknown:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown AGVs: {unknown}")


def _audit_publish(
    st: AppState, p: Principal, kind: str, doc_id: str, version: int, results: dict[int, PublishResult]
) -> None:
    for agv_id, r in results.items():
        st.store.audit(
            p.username,
            p.role.value,
            f"publish_{kind}",
            agv_id,
            {"doc_id": doc_id, "version": version},
            ok=r.ok,
            message=r.message,
        )


# ------------------------------------------------------------------ maps


class MapImport(BaseModel):
    map_id: Identifier
    name: str = ""
    resolution_m: float
    origin_x: float = 0.0
    origin_y: float = 0.0
    occupied_thresh: float = DEFAULT_OCCUPIED_THRESH
    free_thresh: float = DEFAULT_FREE_THRESH
    image_base64: str = Field(min_length=1)  # PNG/PGM/any image Pillow reads; converted to 8-bit gray PNG


@router.get("/maps")
def list_maps(_: UserDep, st: StateDep) -> list[dict[str, Any]]:
    return st.maps.list_latest()


@router.get("/maps/{map_id}")
def get_map(map_id: str, _: UserDep, st: StateDep, version: int | None = None) -> dict[str, Any]:
    meta = st.maps.meta(map_id, version)
    if meta is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"map {map_id} not found")
    return meta


@router.get("/maps/{map_id}/versions")
def map_versions(map_id: str, _: UserDep, st: StateDep) -> list[dict[str, Any]]:
    return st.maps.versions(map_id)


@router.get("/maps/{map_id}/image", response_class=Response, responses={200: {"content": {"image/png": {}}}})
def map_image(map_id: str, _: UserDep, st: StateDep, version: int | None = None) -> Response:
    m = st.maps.get(map_id, version)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"map {map_id} not found")
    return Response(
        m.image_png,
        media_type="image/png",
        headers={"ETag": f'"{m.checksum}"', "Cache-Control": "private, max-age=3600"},
    )


@router.post("/maps/import", status_code=status.HTTP_201_CREATED)
def import_map(body: MapImport, p: EngineerDep, st: StateDep) -> dict[str, Any]:
    try:
        raw = base64.b64decode(body.image_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "image_base64 is not valid base64") from exc
    try:
        png, width, height = normalize_map_image(raw)
        doc = MapDoc(
            map_id=body.map_id,
            version=0,
            name=body.name or body.map_id,
            resolution_m=body.resolution_m,
            origin=Pose2D(x=body.origin_x, y=body.origin_y),
            width=width,
            height=height,
            occupied_thresh=body.occupied_thresh,
            free_thresh=body.free_thresh,
            image_png=png,
        )
        stored = st.maps.save(doc, p.username)
    except (DocumentError, ValueError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    st.store.audit(
        p.username, p.role.value, "import_map", None, {"map_id": stored.map_id, "version": stored.version}
    )
    meta = st.maps.meta(stored.map_id, stored.version)
    assert meta is not None
    return meta


@router.delete("/maps/{map_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_map(map_id: str, p: EngineerDep, st: StateDep) -> None:
    if st.maps.delete(map_id) == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"map {map_id} not found")
    st.store.audit(p.username, p.role.value, "delete_map", None, {"map_id": map_id})


@router.post("/maps/{map_id}/publish", response_model=PublishOut)
def publish_map(map_id: str, body: PublishBody, p: EngineerDep, st: StateDep) -> PublishOut:
    m = st.maps.get(map_id, body.version)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"map {map_id} not found")
    _known_agvs(st, body.agv_ids)
    results = publish(
        st.fleet,
        st.db,
        p,
        ConfigKind.MAP,
        map_id,
        m.version,
        m.to_wire(),
        body.agv_ids,
        force=body.force,
        activate=body.activate,
    )
    _audit_publish(st, p, "map", map_id, m.version, results)
    return PublishOut(kind="map", doc_id=map_id, version=m.version, results=results)


# ------------------------------------------------------------------ SLAM on an AGV


class MappingStop(BaseModel):
    map_id: Identifier
    name: str = ""


class MappingStart(BaseModel):
    auto: bool = False


@router.post("/agvs/{agv_id}/mapping/start", response_model=CommandReply)
def start_mapping(
    agv_id: int, p: EngineerDep, st: StateDep, body: MappingStart | None = None
) -> CommandReply:
    """Start SLAM. `auto`: the AGV then explores by itself until nothing reachable is left."""
    params = {"auto": True} if body is not None and body.auto else {}
    return run_command(st, p, agv_id, CommandName.START_MAPPING, params)


class LiveMapOut(BaseModel):
    stamp: float  # AGV time of this map; pass it as `after` to get only a newer one
    resolution_m: float
    origin: Pose2D
    width: int
    height: int
    occupied_thresh: float = DEFAULT_OCCUPIED_THRESH
    free_thresh: float = DEFAULT_FREE_THRESH
    image_base64: str  # in the same answer as the size and origin: both change while the map grows


@router.get(
    "/agvs/{agv_id}/live-map", response_model=LiveMapOut, responses={204: {"description": "nothing newer"}}
)
def live_map(agv_id: int, _: UserDep, st: StateDep, after: float | None = None) -> LiveMapOut | Response:
    """The SLAM map so far while the AGV is mapping (404 when it is not, or has not sent one yet)."""
    msg, _age = st.registry.stream(agv_id, LiveMapMsg.TOPIC)
    if not isinstance(msg, LiveMapMsg):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"AGV {agv_id} has no live map")
    if after is not None and msg.stamp == after:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    return LiveMapOut(
        stamp=msg.stamp,
        resolution_m=msg.resolution_m,
        origin=msg.origin,
        width=msg.width,
        height=msg.height,
        image_base64=base64.b64encode(msg.image_png).decode("ascii"),
    )


@router.post("/agvs/{agv_id}/mapping/stop")
def stop_mapping(agv_id: int, body: MappingStop, p: EngineerDep, st: StateDep) -> dict[str, Any]:
    """Stop SLAM, have the AGV save the map, download it and store it as a new PC version."""
    reply = run_command(st, p, agv_id, CommandName.STOP_MAPPING, {"map_id": body.map_id, "name": body.name})
    if not reply.ok:
        raise HTTPException(status.HTTP_409_CONFLICT, reply.message)
    got = st.fleet.config(
        agv_id,
        ConfigRequest(op=ConfigOp.GET, kind=ConfigKind.MAP, doc_id=body.map_id, user=p.username, role=p.role),
    )
    if got is None:
        raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT, "AGV saved the map but did not send it")
    if not got.ok or not isinstance(got.body, dict):
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"AGV could not send the map: {got.message}")
    try:
        doc = MapDoc.model_validate(got.body)
        if not doc.checksum_ok():
            raise DocumentError("map checksum mismatch")
        stored = st.maps.save(doc.model_copy(update={"name": body.name or doc.name}), p.username, agv_id)
    except (DocumentError, ValueError) as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"invalid map from AGV: {exc}") from exc
    st.store.audit(
        p.username, p.role.value, "save_map", agv_id, {"map_id": stored.map_id, "version": stored.version}
    )
    meta = st.maps.meta(stored.map_id, stored.version)
    assert meta is not None
    return meta


# ------------------------------------------------------------------ route graphs and missions


class DocSave(BaseModel):
    doc: dict[str, Any]
    base_version: int | None = Field(default=None, ge=0)  # optimistic locking: 409 if not the latest


class DocValidate(BaseModel):
    doc: dict[str, Any]


class ValidationOut(BaseModel):
    ok: bool
    errors: list[str]
    warnings: list[str]


class DocSaved(BaseModel):
    doc_id: str
    version: int
    checksum: str
    validation: ValidationOut
    doc: dict[str, Any]


def _doc_routes(kind: DocKind, prefix: str) -> None:
    label = kind.value.replace("_", " ")

    def parse(body: dict[str, Any]) -> RouteGraph | MissionProgram:
        try:
            return DocStore.parse(kind, body)
        except DocumentError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    @router.get(f"/{prefix}", name=f"list_{prefix}")
    def list_docs(_: UserDep, st: StateDep) -> list[dict[str, Any]]:
        return st.docs.list_latest(kind)

    @router.get(f"/{prefix}/{{doc_id}}", name=f"get_{kind.value}")
    def get_doc(doc_id: str, _: UserDep, st: StateDep, version: int | None = None) -> dict[str, Any]:
        doc = st.docs.latest_doc(kind, doc_id, version)
        if doc is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"{label} {doc_id} not found")
        return doc.to_doc()

    @router.get(f"/{prefix}/{{doc_id}}/versions", name=f"{kind.value}_versions")
    def doc_versions(doc_id: str, _: UserDep, st: StateDep) -> list[dict[str, Any]]:
        return st.docs.versions(kind, doc_id)

    @router.post(f"/{prefix}/validate", response_model=ValidationOut, name=f"validate_{kind.value}")
    def validate_doc(body: DocValidate, _: UserDep, st: StateDep) -> ValidationOut:
        v = st.docs.validate(parse(body.doc))
        return ValidationOut(ok=v.ok, errors=v.errors, warnings=v.warnings)

    @router.put(f"/{prefix}/{{doc_id}}", response_model=DocSaved, name=f"save_{kind.value}")
    def save_doc(doc_id: str, body: DocSave, p: EngineerDep, st: StateDep) -> DocSaved:
        doc = parse(body.doc)
        if st.docs.doc_id(doc) != doc_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"document id does not match the URL ({doc_id})")
        v = st.docs.validate(doc)
        try:
            stored = st.docs.save(kind, doc, p.username, body.base_version)
        except VersionConflictError as exc:
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"{label} changed meanwhile; latest is v{exc.latest}"
            ) from exc
        st.store.audit(
            p.username,
            p.role.value,
            f"save_{kind.value}",
            None,
            {"doc_id": doc_id, "version": stored.version, "valid": v.ok},
        )
        return DocSaved(
            doc_id=doc_id,
            version=stored.version,
            checksum=stored.checksum,
            validation=ValidationOut(ok=v.ok, errors=v.errors, warnings=v.warnings),
            doc=stored.to_doc(),
        )

    @router.delete(
        f"/{prefix}/{{doc_id}}", status_code=status.HTTP_204_NO_CONTENT, name=f"delete_{kind.value}"
    )
    def delete_doc(doc_id: str, p: EngineerDep, st: StateDep) -> None:
        if st.docs.delete(kind, doc_id) == 0:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"{label} {doc_id} not found")
        st.store.audit(p.username, p.role.value, f"delete_{kind.value}", None, {"doc_id": doc_id})

    @router.post(f"/{prefix}/{{doc_id}}/publish", response_model=PublishOut, name=f"publish_{kind.value}")
    def publish_doc(doc_id: str, body: PublishBody, p: EngineerDep, st: StateDep) -> PublishOut:
        doc = st.docs.latest_doc(kind, doc_id, body.version)
        if doc is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"{label} {doc_id} not found")
        v = st.docs.validate(doc)
        if not v.ok:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{label} is invalid: {'; '.join(v.errors)}")
        _known_agvs(st, body.agv_ids)
        results = publish(
            st.fleet,
            st.db,
            p,
            kind.config_kind,
            doc_id,
            doc.version,
            doc.to_doc(),
            body.agv_ids,
            force=body.force,
        )
        _audit_publish(st, p, kind.value, doc_id, doc.version, results)
        return PublishOut(kind=kind.value, doc_id=doc_id, version=doc.version, results=results)


_doc_routes(DocKind.ROUTE_GRAPH, "route-graphs")
_doc_routes(DocKind.MISSION, "missions")


# ------------------------------------------------------------------ what is stored on an AGV


@router.get("/agvs/{agv_id}/config/{kind}", response_model=list[ConfigItem])
def agv_config(agv_id: int, kind: ConfigKind, p: UserDep, st: StateDep) -> list[ConfigItem]:
    _known_agvs(st, [agv_id])
    reply = st.fleet.config(agv_id, ConfigRequest(op=ConfigOp.LIST, kind=kind, user=p.username, role=p.role))
    if reply is None:
        raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT, f"AGV {agv_id} did not answer")
    if not reply.ok:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, reply.message)
    return reply.items


# ------------------------------------------------------------------ navigation goal


class GoalBody(BaseModel):
    node_id: Identifier | None = None
    x: float | None = None
    y: float | None = None
    theta: float = 0.0

    @model_validator(mode="after")
    def _one_kind(self) -> GoalBody:
        has_pose = self.x is not None and self.y is not None
        if (self.node_id is None) == (not has_pose) or (self.node_id is not None and has_pose):
            raise ValueError("give either node_id, or x and y")
        for v in (self.x, self.y, self.theta):
            if v is not None and not math.isfinite(v):
                raise ValueError("x, y and theta must be finite")
        return self


class GoalOut(BaseModel):
    reply: CommandReply
    warnings: list[str] = Field(default_factory=list)


@router.post("/agvs/{agv_id}/goal", response_model=GoalOut)
def send_goal(
    agv_id: int,
    body: GoalBody,
    p: UserDep,
    st: StateDep,
    check_map: bool = Query(True, description="reject poses that are not free in the AGV's map"),
) -> GoalOut:
    """Navigation goal: a route-graph node or a free map pose (checked against the AGV's active map)."""
    warnings: list[str] = []
    if body.node_id is not None:
        return GoalOut(reply=run_command(st, p, agv_id, CommandName.GOTO_NODE, {"node_id": body.node_id}))
    assert body.x is not None and body.y is not None
    view = st.registry.view(agv_id)
    if view is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"AGV {agv_id} unknown")
    map_id = (view.get("status") or {}).get("map_id", "")
    m = st.maps.get(map_id) if map_id else None
    if m is None:
        warnings.append(f"AGV map {map_id or '(none)'} not on the PC: goal not checked against the map")
    elif check_map:
        cell = check_free(m, body.x, body.y)
        if not cell.ok:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, f"goal ({body.x:.2f}, {body.y:.2f}) is {cell.reason}"
            )
    reply = run_command(st, p, agv_id, CommandName.GOTO_POSE, {"x": body.x, "y": body.y, "theta": body.theta})
    return GoalOut(reply=reply, warnings=warnings)


# ------------------------------------------------------------------ site roster


ROSTER_FILE = "roster.json"


class RosterBody(BaseModel):
    agv_ids: list[int] = Field(min_length=1)
    out_of_service: list[int] = Field(default_factory=list)


class RosterOut(BaseModel):
    roster: dict[str, Any] | None
    results: dict[int, PublishResult] = Field(default_factory=dict)


def _load_roster(st: AppState) -> Roster | None:
    path = st.settings.data_dir / ROSTER_FILE
    if not path.exists():
        return None
    return Roster.model_validate(json.loads(path.read_text(encoding="utf-8")))


@router.get("/fleet/roster", response_model=RosterOut)
def get_roster(_: UserDep, st: StateDep) -> RosterOut:
    r = _load_roster(st)
    return RosterOut(roster=r.to_doc() if r else None)


@router.put("/fleet/roster", response_model=RosterOut)
def put_roster(body: RosterBody, p: EngineerDep, st: StateDep) -> RosterOut:
    """Store the site roster on the PC and publish it to every listed AGV (their zone-lock quorum base)."""
    prev = _load_roster(st)
    version = max(int(time.time()), (prev.roster_version + 1) if prev else 1)
    try:
        roster = Roster(roster_version=version, agv_ids=body.agv_ids, out_of_service=body.out_of_service)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    if not set(roster.out_of_service) <= set(roster.agv_ids):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "out_of_service must be a subset of agv_ids")
    path = st.settings.data_dir / ROSTER_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(roster.to_doc()), encoding="utf-8")
    targets = [i for i in roster.agv_ids if st.registry.exists(i)]
    results = publish(st.fleet, st.db, p, ConfigKind.ROSTER, ROSTER_DOC_ID, version, roster.to_doc(), targets)
    st.store.audit(
        p.username,
        p.role.value,
        "set_roster",
        None,
        {"version": version, "agv_ids": roster.agv_ids, "out_of_service": roster.out_of_service},
    )
    _audit_publish(st, p, "roster", ROSTER_DOC_ID, version, results)
    return RosterOut(roster=roster.to_doc(), results=results)


# ------------------------------------------------------------------ detection rules (traffic_protocol.md §7)


RULES_FILE = "detection_rules.json"


class RulesBody(BaseModel):
    rules: list[DetectionRule] = Field(default_factory=list)


class RulesOut(BaseModel):
    detection_rules: dict[str, Any] | None
    results: dict[int, PublishResult] = Field(default_factory=dict)


def _load_rules(st: AppState) -> DetectionRules | None:
    path = st.settings.data_dir / RULES_FILE
    if not path.exists():
        return None
    return DetectionRules.model_validate(json.loads(path.read_text(encoding="utf-8")))


@router.get("/fleet/detection-rules", response_model=RulesOut)
def get_detection_rules(_: UserDep, st: StateDep) -> RulesOut:
    r = _load_rules(st)
    return RulesOut(detection_rules=r.to_doc() if r else None)


@router.put("/fleet/detection-rules", response_model=RulesOut)
def put_detection_rules(body: RulesBody, p: EngineerDep, st: StateDep) -> RulesOut:
    """Store the site's detection rules and publish them to every known AGV (they run on the AGV)."""
    prev = _load_rules(st)
    version = max(int(time.time()), (prev.version + 1) if prev else 1)
    try:
        rules = DetectionRules(version=version, rules=body.rules)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    path = st.settings.data_dir / RULES_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rules.to_doc()), encoding="utf-8")
    targets = st.registry.ids()
    results = publish(
        st.fleet,
        st.db,
        p,
        ConfigKind.DETECTION_RULES,
        DETECTION_RULES_DOC_ID,
        version,
        rules.to_doc(),
        targets,
    )
    st.store.audit(
        p.username,
        p.role.value,
        "set_detection_rules",
        None,
        {"version": version, "rules": [r.name for r in rules.rules]},
    )
    _audit_publish(st, p, "detection_rules", DETECTION_RULES_DOC_ID, version, results)
    return RulesOut(detection_rules=rules.to_doc(), results=results)
