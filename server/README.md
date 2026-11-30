# server — FCS PC backend (`fcs_server`)

**Purpose:** fleet registry, REST commands, WebSocket telemetry, users/roles (JWT), audit log, alarms and
events in SQLite. Talks to the AGVs **only** through the fleet API over Zenoh (`fleet_api`, zenoh-python),
no ROS. Runs natively on Windows (Windows service via PyInstaller comes in P4.3; systemd on Linux).
Spec: `docs/backend_api.md`.

## Run (PowerShell, repo root)

```powershell
.\scripts\setup.ps1          # once
.\scripts\sim.ps1            # terminal 1: 5 simulated AGVs
.\scripts\backend.ps1        # terminal 2: http://127.0.0.1:8470, docs at /api/v1/docs
```

First start creates `server/data/fcs.db`, a JWT secret, and the `admin` user; the generated password is in
`server/data/initial_admin_password.txt` (change it, then delete the file). `--no-fleet` starts without
Zenoh (UI work without AGVs).

## Configuration

Defaults < `server/fcs_server.toml` (or `$FCS_CONFIG`) < environment `FCS_<KEY>`. All keys, units and
defaults: [config/fcs_server.example.toml](config/fcs_server.example.toml). Important ones: `bind_host`
(LAN access), `zenoh_connect` / `zenoh_listen`, `offline_timeout_s`, `telemetry_hz`.

AGV journal upload (P4.2, `sync.py`): `journal_sync_s` (5 s between uploads per online AGV), `journal_chunk_records`
(2000 per query), `journal_max_chunks` (20 per AGV and round), `journal_retention_days` (30: uploaded track points and
AGV logs older than this are deleted daily). See docs/fleet_api.md §7.

## Service, packaging, backup (P4.3)

`fcs-server run|backup|restore|service` (`__main__.py`); the frozen `fcs-backend` executable has the same commands.
`service.py` runs uvicorn until stopped and hosts the Windows service `FCSBackend` (files in `%ProgramData%\FCS`).
`backup.py`: zip with the database (SQLite online backup), JWT secret, config and a manifest with SHA-256 per file;
restore refuses damaged backups, newer schemas and a running backend, rolls back if a file is still in use, and keeps
replaced files in `data/pre-restore-<time>/`. Admin download: `GET /api/v1/admin/backup`. Installers:
deploy/README.md.

## What is implemented (P1.5)

| Area | Endpoints |
|---|---|
| Auth / users | `POST /auth/login`, `GET /auth/me`, `POST /auth/password`, `GET/POST/PATCH/DELETE /users` (admin) |
| Fleet | `GET /agvs`, `GET/PATCH/DELETE /agvs/{id}`, `POST /agvs/{id}/commands`, `POST/DELETE /agvs/{id}/control`, `POST /fleet/stop-all` |
| Records | `GET /alarms`, `POST /alarms/{id}/ack`, `GET /audit`, `GET /events` |
| Map Studio (P1.7) | maps (list, versions, PNG image, import, publish), SLAM start/stop on an AGV, route graphs and missions (validate, versioned save with optimistic locking, publish, rollback with `force`), `GET /agvs/{id}/config/{kind}`, `POST /agvs/{id}/goal` |
| Diagnostics (P2.4) | `GET /faults`, `GET /agvs/{id}/diagnostics`, `GET /logs/{id}`, `GET /logs/{id}/export` |
| WebSocket | `/ws/telemetry?token=` (snapshot, 10 Hz coalesced status, alarms, events, online/offline, subscribable scan/path/health/sonar/detections), `/ws/teleop/{id}?token=&session=` |

Safety-related behaviour: role checks per command (`fleet_api.models.COMMAND_MIN_ROLE`; release E-stop needs
engineer) — the AGV re-checks; every command, denied attempt, login and AGV state change is audited
(rule 8); teleop is clamped to the manual limit here as well as on the AGV and only accepted from the
control-lock holder; STOP ALL broadcasts and confirms per AGV; an AGV is OFFLINE when its liveliness token
disappears or no status arrives for `offline_timeout_s`.

Not yet: parameters, logs, video endpoints (P2–P3); Windows service packaging (P4.3).

## Layout

`config.py` settings · `db.py` schema + `migrations/` (Alembic, run automatically at start) · `security.py`
argon2 + JWT · `registry.py` live AGV state · `fleet.py` Zenoh link · `telemetry.py` WS fan-out ·
`store.py` DB writer + audit · `control.py` control locks · `documents.py` maps / route graphs / missions,
validation, publishing · `api/` routes · `app.py` factory.

## Test

```powershell
cd server; ..\.venv\Scripts\python.exe -m pytest; ..\.venv\Scripts\python.exe -m ruff check .; ..\.venv\Scripts\python.exe -m mypy
```
`tests/test_integration.py` runs 3 fake AGVs in-process over real Zenoh (needs `fake_agv` installed).
