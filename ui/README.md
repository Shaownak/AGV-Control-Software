# ui — FCS desktop app (Tauri 2 + React + TypeScript)

**Purpose:** the operator / engineer / admin app. Talks only to the local backend (REST `/api/v1` +
WebSockets on `127.0.0.1:8470`); the same UI also runs in a browser for optional LAN access (it then talks to
the PC it was loaded from).

**Stack:** Vite 8, React 19, TypeScript 5.9 (strict), Tailwind 4 with our own design system (src/design-system:
Radix + class-variance-authority), Zustand 5, TanStack Query 5, PixiJS 8 (2D map), React Three Fiber 9 + drei +
postprocessing (3D, lazy), Motion 14 (animation), uPlot (live charts), Geist + Geist Mono (bundled, OFL), lucide
icons, Vitest 5, Playwright 1.65, ESLint 10 (typescript-eslint strict type-checked). Tauri 2.12 shell: frameless window
with Mica / acrylic backdrop (window-vibrancy), tray icon, notifications.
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
| Live mapping (TB.7) | While an AGV maps, the Fleet (2D, 3D), Map Studio and chase views show its growing map, unexplored space dark, and the driven path (`map/liveMap.ts`, `three/useSceneMap.ts`). With a real AGV the synthetic factory hall is never shown. "Suggest routes" in the route editor (`map/suggestRoutes.ts`) proposes lanes along the centre of the free floor as one undoable, unsaved edit |
| Route editor (P3.1) | Map Studio mode "Route editor": Node tool (click the floor to add a waypoint/station/charger/dock, 0.05 m snap), Lane tool (click node after node to chain lanes, empty floor ends), Select tool (click to select, drag nodes, shift-drag pans); properties panel (id, type, x/y, heading; lane direction + reverse, width, speed limit, passing, lock zone); undo/redo (Ctrl+Z / Ctrl+Y), Delete, Esc; live server validation against the map (errors block publishing, warnings such as intersections without a lock zone are shown); save as the next version (conflicts detected), load older versions, publish a saved version to chosen AGVs as their active graph with per-AGV results |
| Diagnostics (P2.4) | per AGV: health checklist + system metrics + self-test (engineer), active faults with the library's cause and numbered fix steps (alarms and Arduino fault bits), log viewer (time window, level, search, export to a text file), event history; searchable fault-code library |
| Shortcuts | Space = pause/resume selected AGV, Esc = soft E-stop selected AGV, WASD/QE in Manual Drive |
| Native (Tauri) | window, tray icon (left click shows, menu Show/Quit), OS notifications for error/critical alarms, full screen / `--kiosk`, strict CSP |
| Camera panel (P2.3) | In the Fleet context panel of the selected AGV: one button per camera the AGV reports, live WebRTC video played straight from the AGV's MediaMTX (WHEP, `lib/whep.ts`, retries while the stream starts), the AGV's detections drawn on top (`lib/overlay.ts`, people in red, vehicles in amber, stale boxes hidden after 1.5 s), detections on/off. The stream is requested through `POST /api/v1/agvs/{id}/video` (start, keepalive every 5 s, stop on close); the AGV stops it 15 s after the last keepalive. The desktop CSP allows WHEP on port 8889. |
| Settings (P3.5) | Site roster (AGV ids, out of service, publish to the AGVs) and the detection rules editor (class, zone, distance, action slow/stop/alarm, speed, min score, hold; live validation; publish to all AGVs with per-AGV results) |
| Tuning (P3.6) | Per-AGV parameters (live / after-restart marks, range checks), save as a version with a note, version history with rollback; calibration wizards with control lock, prompts, live plots and proposals copied into the draft. Roles from one table (`api/permissions.ts`) |
| Later | Missions, Tuning, Settings, launch at login |

## Missions screen (P4.5a)

`screens/Missions.tsx` (logic in `missionsLogic.ts`): the mission list; a step editor (go to / wait / wait for signal /
dock / charge until / loop, node pickers from the route graph, a charge-when-low rule) with local checks, server
validation against the route graph, and versioned save (engineer); publish to selected AGVs, which shows the version
stored on each AGV (engineer); start / pause / resume / cancel and signals for "wait for signal" steps (operator);
live progress from `AgvStatus.mission`. Edits are functional state updates, so quick successive edits are never lost.

## Performance, states, accessibility (P4.4)

- **Telemetry batching.** The backend sends one WebSocket frame per AGV per tick (10 AGVs at 10 Hz = 100 frames/s).
  `TelemetrySocket` queues the frames and applies them in one store update every `FLUSH_MS` (50 ms). It uses a timer,
  not requestAnimationFrame, so the queue also drains in a hidden window.
- **Render budget.** `AgvCard` is memoized, so a status of one AGV re-renders only its card. The top bar subscribes to
  counts, and pickers use `useAgvRoster()` (ids, names, online), which changes only with the roster. `src/perf.test.tsx`
  pins the budget: 100 status frames give 10 commits and 100 card renders (before: 101 commits and 1010 card renders).
- **States.** `components/ui/state.tsx` provides `LoadingState` (polite live region), `EmptyState` (what to do next)
  and `ErrorState` (alert + Retry); `queryState()` picks one for a query. `ConnectionBanner` shows while the
  backend link is down; values stay on screen marked stale.
- **Accessibility.**
  - `src/a11y.test.tsx` runs axe-core on every screen and the shell.
  - Every screen has an h1 (visually hidden) and card titles are h2.
  - There is a "Skip to content" link, a visible `:focus-visible` outline everywhere, and `prefers-reduced-motion` is
    honoured.
  - Status colours are per theme, so text in them is at least 4.3:1 (light theme 4.3 to 7.6:1, dark 4.6 to 8:1),
    and status is always shown as icon + text, never colour alone.
  - Colour contrast is not checked by axe in jsdom: the values are documented in `src/index.css`.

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

## UI Transformation ("Precision Mission Control", 2026-12)

| Part | Where |
|---|---|
| Design tokens | `src/index.css` (CSS variables per theme, `@theme inline` for Tailwind; `.dark` / `.light` can nest), `src/design-system/tokens.ts` (status hexes, motion, accent maths for canvas / WebGL) |
| White-label | `src/branding.ts` + `src/assets/brand/` (name, wordmark, logo, accents, lock) |
| Design system | `src/design-system/` (Button, Card/Panel glass x3, StatusChip, Field/Input/Select, Tabs, Switch, Slider, Dialog, Popover, Skeleton, State, Illustration, DataViz: ticker, rings, arc gauge, sparkline, signal bars, KPI tile, LiveChart). `components/ui/*` re-export it. Showcase screen in dev builds (rail "Showcase") |
| Shell | `src/shell/` (TitleBar, CommandPalette Ctrl+K, SafetyBanners, Splash + bootSteps, ErrorBoundary, useAppearance), `components/TopBar.tsx` (command bar), `components/NavRail.tsx`, `components/StopAllButton.tsx` |
| Sound | `src/sound/engine.ts` (Web Audio synthesis, categories, debounce, voice cap, alarm floor), `useSoundEvents.ts` |
| Preferences | `src/prefs.ts` (accent, reduce motion, 3D quality + detected GPU class, sound, rail, 2D/3D) |
| 3D | `src/three/` (AgvModel procedural, FleetScene3D digital twin, SceneParts, AgvViewer, ChaseView, quality presets, StaticEnvironment, hotspots) |
| KPIs | `src/fleet/kpis.ts` (counts, history, uptime, battery estimate, missions today, all derived in the UI) |
| Cockpit HUD | `src/drive/Hud.tsx` + `screens/ManualDrive.tsx` |
| AGV Detail | `screens/AgvDetail.tsx` |
| E2E | `e2e/` (`mockBackend.ts`, `visual.spec.ts`, `stop-all.spec.ts`, fixtures from `make_fixtures.py`; live helpers `live-check.mjs`, `perf-measure.mjs`, `peek.mjs` with the isolated live backend `live-backend.ps1` + `seed_live.py`) |

Safety in the UI: STOP ALL lives in the command bar (z 80) above dialogs (z 40/50), the palette (z 70) and the
banners; it sends synchronously in the click handler before any animation or sound. Critical alarms and latched
E-stops are banners that only go away when acknowledged / released; the splash closes at once on a critical alarm;
toasts sit inside the content area so they never cover a banner. A crash in one screen shows an error state and
leaves the shell (and STOP ALL) working.

Performance: telemetry is still batched per 50 ms (P4.4); 3D reads the stores in `useFrame` (no React render per
message), labels re-render on value change only, floor labels are GPU sprites, the shadow map updates every 3rd frame
in Balanced, the environment map is built once. 3D, charts, editors and most screens are lazy chunks.

### Matte refinement (UI.18)
Dark theme is matte black (#0a0a0a background, neutral graphite surfaces #121212 / #181818 / #1c1c1c, hairline
white-alpha borders); light theme is neutral paper white. No gradients, glows or coloured borders anywhere in the
chrome: solid buttons (primary is monochrome: white on black / black on white), neutral status chips with a coloured
dot + icon + label, a neutral disabled state for every button variant, 6 / 8 / 10 / 12 px radii, Geist / Geist Mono.
The default accent is "Graphite" (monochrome); Signal blue, Teal and Copper remain as options. The placeholder mark is
drawn inline in the text colour (`shell/BrandMark.tsx`; a client logo file is used when `BRANDING.useLogoFile`).
Light mode: lanes blend normally instead of additively, bloom only runs in the dark theme, and 2D/3D labels, paths
and lane colours follow the theme. `e2e/review.spec.ts` (`FCS_REVIEW=1`) captures every screen in both themes with
the 3D views for design review.

