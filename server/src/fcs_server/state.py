"""Process-wide application state, created by `create_app`."""

from __future__ import annotations

from dataclasses import dataclass

from fleet_api.limits import SafetyLimits

from .config import Settings
from .control import ControlLocks
from .db import Database
from .documents import DocStore, MapStore
from .fleet import FleetLink
from .registry import Registry
from .security import TokenService
from .store import Store
from .sync import JournalSync
from .telemetry import TelemetryHub


@dataclass
class AppState:
    settings: Settings
    db: Database
    store: Store
    registry: Registry
    hub: TelemetryHub
    fleet: FleetLink
    tokens: TokenService
    control: ControlLocks
    limits: SafetyLimits
    maps: MapStore
    docs: DocStore
    sync: JournalSync
