# ui — FCS desktop app (Tauri 2 + React + TypeScript)

**Purpose:** the operator / engineer / admin app. Talks only to the local backend (REST `/api/v1` +
WebSockets on `127.0.0.1:8470`); the same UI also runs in a browser for optional LAN access (it then talks to
the PC it was loaded from).

**Stack:** Vite 8, React 19, TypeScript 5.9 (strict), Tailwind 4 with shadcn-style components (Radix +
class-variance-authority), Zustand 5, TanStack Query 5, PixiJS 8 (map), lucide icons, Vitest 5, ESLint 10
(typescript-eslint strict type-checked). Tauri 2.12 shell with tray icon and notifications.
TypeScript 7 is not used yet: typescript-eslint and openapi-typescript require TS < 6.1.

## Run (Windows, from the repo root)

```powershell
.\scripts\setup.ps1          # once: Python packages + npm ci
.\scripts\sim.ps1            # terminal 1: simulated AGVs
.\scripts\backend.ps1        # terminal 2: backend on 127.0.0.1:8470
cd ui; npm run tauri dev     # terminal 3: desktop app (or `npm run dev` + http://127.0.0.1:1420 in a browser)
```

First login: user `admin`, password in `server/data/initial_admin_password.txt`.

Desktop build: `npm run tauri build` (Windows `.msi` in `src-tauri/target/release/bundle/msi/`; installer
packaging with the backend service comes in P4.3). `fcs-ui.exe --kiosk` starts full screen.

## What is in P1.6

| Screen / part | Status |
|---|---|
| Shell | top bar (site, online count, alarm count, live/offline indicator, theme, full screen, user, **STOP ALL** always visible), navigation rail, login, toasts, dark theme by default + light theme |
| Fleet Overview | AGV cards (status colour + icon, battery, link type/signal, mission, stale age), live PixiJS map (status-coloured footprints with heading, paths, LiDAR scan of the selected AGV, map image when the PC has the AGV's map, zoom/pan/fit, click to select), context panel (speed, limit, pose, localization, pause/resume, soft E-stop, release E-stop for engineers with confirmation, enable/disable motion, speed-limit slider), alarm drawer (active alarms with suggested fix + acknowledge, recent events) |
| Manual Drive | take/release the control lock, two virtual joysticks (translate / rotate; holding = dead-man), WASD + QE keyboard, gamepad (hold LB/RB), drive/crab/spin presets, speed slider (≤ 0.3 m/s), dead-man indicator, 20 Hz teleop over `/ws/teleop`, E-STOP, mini-map, camera placeholder |
| Map Studio (P1.7) | maps on the PC (list with size/resolution/source, import of map_saver images with resolution + origin, delete), SLAM on an AGV (start, stop and save under a map id), publish a map to chosen AGVs (optionally as their active map) with per-AGV results, navigation goals by clicking the map (drag = heading) or a route node, route-graph overlay |
| Route editor (P3.1) | Map Studio mode "Route editor": Node tool (click the floor to add a waypoint/station/charger/dock, 0.05 m snap), Lane tool (click node after node to chain lanes, empty floor ends), Select tool (click to select, drag nodes, shift-drag pans); properties panel (id, type, x/y, heading; lane direction + reverse, width, speed limit, passing, lock zone); undo/redo (Ctrl+Z / Ctrl+Y), Delete, Esc; live server validation against the map (errors block publishing, warnings such as intersections without a lock zone are shown); save as the next version (conflicts detected), load older versions, publish a saved version to chosen AGVs as their active graph with per-AGV results |
| Diagnostics (P2.4) | per AGV: health checklist + system metrics + self-test (engineer), active faults with the library's cause and numbered fix steps (alarms and Arduino fault bits), log viewer (time window, level, search, export to a text file), event history; searchable fault-code library |
| Shortcuts | Space = pause/resume selected AGV, Esc = soft E-stop selected AGV, WASD/QE in Manual Drive |
| Native (Tauri) | window, tray icon (left click shows, menu Show/Quit), OS notifications for error/critical alarms, full screen / `--kiosk`, strict CSP |
| Camera panel (P2.3) | In the Fleet context panel of the selected AGV: one button per camera the AGV reports, live WebRTC video played straight from the AGV's MediaMTX (WHEP, `lib/whep.ts`, retries while the stream starts), the AGV's detections drawn on top (`lib/overlay.ts`, people in red, vehicles in amber, stale boxes hidden after 1.5 s), detections on/off. The stream is requested through `POST /api/v1/agvs/{id}/video` (start, keepalive every 5 s, stop on close); the AGV stops it 15 s after the last keepalive. The desktop CSP allows WHEP on port 8889. |
| Settings (P3.5) | Site roster (AGV ids, out of service, publish to the AGVs) and the detection rules editor (class, zone, distance, action slow/stop/alarm, speed, min score, hold; live validation; publish to all AGVs with per-AGV results) |
| Tuning (P3.6) | Per-AGV parameters (live / after-restart marks, range checks), save as a version with a note, version history with rollback; calibration wizards with control lock, prompts, live plots and proposals copied into the draft. Roles from one table (`api/permissions.ts`) |
| Later | Missions, Tuning, Settings, launch at login |

## Layout

```
src/api/        REST client, auth (sessionStorage), telemetry store (pure reducer) + WebSocket, teleop socket, queries
src/generated/  fleet_api.ts (python -m fleet_api.tsgen) and api.ts (npm run gen:api from openapi.json)
src/components/ top bar, STOP ALL, cards, context panel, alarm drawer, ui/ (button, card, dialog, slider)
src/map/        FleetMap (PixiJS) + transform.ts (pure world <-> screen maths)
src/drive/      teleopMath.ts (pure input maths, limits), Joystick, keyboard/gamepad inputs
src/screens/    Login, FleetOverview, ManualDrive, MapStudio (+ mapStudioLogic.ts), placeholders
src-tauri/      Rust shell (tray, notifications, kiosk), tauri.conf.json, capabilities
```

Regenerating types after backend/fleet API changes:
```powershell
..\.venv\Scripts\python.exe -m fleet_api.tsgen
..\.venv\Scripts\python.exe -m fcs_server.openapi ; npm run gen:api
```

## Test

`npm run typecheck`, `npm run lint`, `npm test` (Vitest: telemetry reducer + staleness, teleop limits and
dead-man, map transforms, status colours, backend address, AGV card, STOP ALL, Map Studio import validation /
goal requests / publish summaries, route-graph editing in `map/graphEdit.test.ts`, Settings logic in `screens/settingsLogic.test.ts`). `.\scripts\test.ps1 -Only ui`.
