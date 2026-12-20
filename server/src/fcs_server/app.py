"""FastAPI application factory and lifecycle."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fleet_api.limits import SafetyLimits
from sqlalchemy import select

from .api import admin, agvs, diagnostics, plans, records, replay, tuning, users, ws
from .config import Settings
from .control import ControlLocks
from .db import AgvRecord, Database
from .documents import DocStore, MapStore
from .fleet import FleetLink
from .registry import Registry
from .security import TokenService
from .state import AppState
from .store import Store
from .sync import JournalSync
from .telemetry import TelemetryHub

log = logging.getLogger(__name__)

API_PREFIX = "/api/v1"
INITIAL_PASSWORD_FILE = "initial_admin_password.txt"
VERSION = "0.1.0"


def build_state(settings: Settings) -> AppState:
    settings.ensure_data_dir()
    db = Database(settings.database_url)
    store = Store(db)
    registry = Registry(settings.stale_after_s, settings.offline_timeout_s)
    hub = TelemetryHub(registry, store, settings.telemetry_hz, settings.ws_event_queue)
    fleet = FleetLink(settings, registry, store, hub.post)
    fleet.apps = lambda: hub.client_count
    tokens = TokenService(settings.resolved_jwt_secret(), settings.jwt_expiry_s)
    maps = MapStore(db)
    return AppState(
        settings=settings,
        db=db,
        store=store,
        registry=registry,
        hub=hub,
        fleet=fleet,
        tokens=tokens,
        control=ControlLocks(settings.control_idle_release_s),
        limits=SafetyLimits(),
        maps=maps,
        docs=DocStore(db, maps),
        sync=JournalSync(settings, registry, store, db, fleet.journal),
    )


def create_app(settings: Settings, connect_fleet: bool = True) -> FastAPI:
    state = build_state(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        state.db.migrate()
        state.store.ensure_admin(
            settings.initial_admin_user,
            settings.initial_admin_password,
            settings.data_dir / INITIAL_PASSWORD_FILE,
        )
        with state.db.session() as s:
            for rec in s.scalars(select(AgvRecord)):
                if rec.display_name:
                    state.registry.set_display_name(rec.agv_id, rec.display_name)
        state.store.start()
        if connect_fleet:
            state.fleet.start()
            state.sync.start()
        else:
            state.sync.load()
        await state.hub.start()
        state.store.audit("system", "", "backend_start", message=VERSION)
        try:
            yield
        finally:
            await state.hub.stop()
            state.sync.stop()
            state.fleet.stop()
            state.store.audit("system", "", "backend_stop")
            state.store.stop()
            state.db.dispose()

    app = FastAPI(
        title="FCS backend",
        version=VERSION,
        lifespan=lifespan,
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url=f"{API_PREFIX}/docs",
    )
    app.state.fcs = state
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get(f"{API_PREFIX}/health")
    def health() -> dict[str, object]:
        return {
            "ok": True,
            "version": VERSION,
            "agvs_known": len(state.registry.ids()),
            "ws_clients": state.hub.client_count,
        }

    for module in (users, agvs, records, plans, diagnostics, tuning, replay, admin):
        app.include_router(module.router, prefix=API_PREFIX)
    app.include_router(ws.router)
    return app
