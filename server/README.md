# server — FCS PC backend (`fcs_server`)

**Purpose:** fleet registry, maps, route graphs, missions, alarms, parameters, users/roles (JWT), audit log,
video signalling, log storage. Talks to AGVs **only** through the fleet API over Zenoh (`fleet_api`,
zenoh-python) — no ROS. Exposes REST under `/api/v1` and WebSocket `/ws/telemetry` (10 Hz fan-out) to the UI.

**Runs:** natively on Windows (Windows service via PyInstaller in production; systemd on Linux).

**Run / test:** set up in P1.5. Spec: `docs/backend_api.md`.
