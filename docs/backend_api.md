# Backend API (v1) — UI ↔ `fcs_server`

FastAPI on `127.0.0.1:8470` by default (`FCS_BIND`, LAN access toggle in Settings switches to `0.0.0.0`).
OpenAPI at `/api/v1/openapi.json`; the UI's TypeScript types are generated from it.

## 1. Auth and roles

- `POST /api/v1/auth/login` `{username, password}` → `{access_token, token_type: "bearer", expires_in, user}`.
  JWT (HS256, secret in the uncommitted server config), 12 h expiry. Passwords hashed with argon2/bcrypt.
- `GET /api/v1/auth/me` → current user.
- Roles (cumulative): **operator** < **engineer** < **admin**.

| Action | operator | engineer | admin |
|---|:-:|:-:|:-:|
| View everything, acknowledge alarms | ✔ | ✔ | ✔ |
| Pause / resume / soft E-stop / STOP ALL / speed limit / goto / missions start-stop | ✔ | ✔ | ✔ |
| Manual drive (control lock) | ✔ | ✔ | ✔ |
| **Release E-stop**, clear faults, mapping, edit maps/routes/missions, publish config, tuning, calibration, self-test | | ✔ | ✔ |
| Users, AGV registration, network/LAN settings, backups, reboot Pi | | | ✔ |

Every command and state change is written to the **audit log** with user, role, time, AGV and result
(safety rule 8). Read-only calibration status polls are the one exception (they are keepalives).

`server/tests/test_roles.py` holds the role of every route and fails for an unclassified route; the UI uses
the same table (`ui/src/api/permissions.ts`).

## 2. REST endpoints (`/api/v1`)

| Method & path | Purpose |
|---|---|
| `GET /health` | backend liveness (no auth) |
| `GET /agvs` · `GET /agvs/{id}` | registry: info + latest status + online/stale flags |
| `PATCH /agvs/{id}` · `DELETE /agvs/{id}` | rename / deregister (admin) |
| `POST /agvs/{id}/commands` `{command, params}` | forwards a fleet API command (§3 of fleet_api.md), returns `CommandReply` |
| `POST /fleet/stop-all` | soft E-stop for every AGV (fleet broadcast + per-AGV command) |
| `POST /agvs/{id}/control` · `DELETE /agvs/{id}/control` | acquire / release the manual-control lock → `session_id`. 409 while the holder has a drive socket open, or another user's lock is less than `control_idle_release_s` (10 s) idle. A session left on the AGV by an app that closed, reloaded or crashed is released first (audit `control_takeover`); a lock with no drive socket for `control_idle_release_s` is released by the backend (audit `control_auto_release`), so the AGV leaves MANUAL |
| `GET /maps` · `GET /maps/{id}[?version]` · `GET /maps/{id}/versions` · `GET /maps/{id}/image` (PNG) · `POST /maps/import` (base64 image + resolution/origin) · `DELETE /maps/{id}` · `POST /maps/{id}/publish` `{agv_ids, version?, force?, activate=true}` | maps (P1.7) |
| `GET /agvs/{id}/live-map?after=<stamp>` | the map the AGV is building now (gray PNG as base64 + resolution, origin, size, stamp); 204 = nothing newer than `after`, 404 = not mapping |
| `POST /agvs/{id}/mapping/start` `{auto}` (true: the AGV explores by itself) · `POST /agvs/{id}/mapping/stop` `{map_id, name}` | SLAM on an AGV; stop downloads the saved map and stores it as a new PC version |
| `GET /route-graphs` · `GET /route-graphs/{id}[?version]` · `GET /route-graphs/{id}/versions` · `POST /route-graphs/validate` `{doc}` · `PUT /route-graphs/{id}` `{doc, base_version?}` · `DELETE /route-graphs/{id}` · `POST /route-graphs/{id}/publish` | route graphs (validated incl. free-space check against the referenced map) |
| same under `/missions` | mission programs (validated against their route graph) |
| `GET /agvs/{id}/config/{kind}` | what is stored on the AGV (`map`, `route_graph`, `mission`, …) |
| `GET /params/catalog` | tunable parameters: name, group, unit, default, range, target, live (docs/tuning.md) |
| `GET /agvs/{id}/params[?version]` · `GET /agvs/{id}/params/versions` | latest (or one) parameter version on the PC + the version on the AGV; history with changed names |
| `PUT /agvs/{id}/params` `{values, note, base_version}` · `POST /agvs/{id}/params/rollback` `{version}` | save as a new version and publish (engineer; 409 on a stale base_version); rollback = old values as a new version; replies list `live` / `restart` changes |
| `POST /agvs/{id}/calibration` `{action, session_id, procedure, inputs}` | calibration wizard on the AGV (engineer, needs the control lock's session); `status` polls are not audited |
| `GET /fleet/detection-rules` · `PUT /fleet/detection-rules` `{rules}` | detection rules (engineer): validated, stored on the PC, published to every known AGV (config kind `detection_rules`, doc `site`) |
| `GET /fleet/roster` · `PUT /fleet/roster` `{agv_ids, out_of_service}` | site roster (engineer): stored on the PC, version = increasing timestamp, published to every listed AGV as config kind `roster` / doc `site`; the AGVs' zone-lock quorum base (traffic_protocol.md §1) |
| `POST /agvs/{id}/goal` `{node_id}` or `{x, y, theta}` | navigation goal; poses must be free in the AGV's active map if the PC has it (else a warning) |

Versioning: the PC assigns versions (latest + 1) and checksums on every save; `base_version` gives
optimistic locking (409 if someone saved meanwhile). Drafts may be saved invalid (the reply carries the
validation); publishing re-validates and refuses invalid documents. Publishing returns one result per AGV
(the AGV refuses older versions unless `force`), and every publication is logged and audited.
| `GET /alarms?active=true&agv_id=` · `POST /alarms/{alarm_id}/ack` | alarms |
| `GET /params/{agv_id}` · `PUT /params/{agv_id}` · `GET /params/{agv_id}/history` · `POST /params/{agv_id}/rollback/{version}` | versioned parameters |
| `GET /faults` | fault-code library (`fleet_api.faults`): code, severity, category, title, cause, fix steps, Arduino bit |
| `GET /agvs/{id}/diagnostics` | latest health report + age, decoded Arduino `fault_bits`, active faults with library entries, alarms |
| `GET /logs/{agv_id}?since=&until=&min_level=&limit=` · `GET /logs/{agv_id}/export` | AGV logs uploaded from its journal (also covers time with the PC off; works with the AGV offline); before an AGV's first upload they are fetched live over the fleet API. Export = plain-text file (UTC timestamps), audited |
| `GET /replay?since=&until=&agv_id=&max_points=` | recorded track points (pose, state, speed, battery, mission) and events of a window ≤ 24 h; tracks longer than `max_points` (5000) per AGV are thinned, state changes kept |
| `GET /journal/sync` | per AGV: journal id, last uploaded seq, records still behind, last upload time, records lost before upload |
| `GET /admin/backup` (admin) | backup zip: database, sign-in secret, config, manifest with SHA-256 per file; audited. Restore: `fcs-backend restore FILE` with the backend stopped (deploy/README.md) |
| `POST /video/{agv_id}/{camera}` `{action}` | start / keepalive / stop → `{whep_url}` |
| `GET/POST/PATCH/DELETE /users[/{id}]` | users (admin) |
| `GET /audit?since=&user=&agv_id=` | audit log |
| `GET/PUT /settings` | site settings |

Errors: `{"detail": "...", "code": "..."}` with 400 (validation), 401, 403 (role), 404, 409 (control lock
held by someone else, version conflict), 504 (AGV did not answer).

## 3. WebSocket `/ws/telemetry?token=<jwt>`

Server → client (JSON):

| `type` | Payload | When |
|---|---|---|
| `snapshot` | `{agvs: [AgvView]}` | on connect |
| `status` | `{agv_id, status, stale: bool}` | 10 Hz per AGV (latest-value, coalesced) |
| `online` / `offline` | `{agv_id}` | liveliness changes |
| `alarm` | `AlarmView` | raise / clear / ack |
| `event` | `EventView` | state changes, command results |
| `path` · `scan` · `detections` | `{agv_id, ...}` | only for subscribed AGVs |

Client → server: `{"type": "subscribe", "streams": ["scan:3", "path:*", "detections:3"]}`,
`{"type": "unsubscribe", ...}`. Slow clients get coalesced latest values, never an unbounded queue.

## 4. WebSocket `/ws/teleop/{agv_id}?token=<jwt>&session=<session_id>`

Client sends `{vx, vy, wz, deadman, seq}` at 20 Hz; the backend forwards `TeleopMsg` on Zenoh. If the
socket stalls, the AGV's 300 ms dead-man stops the robot (the backend does not have to).
