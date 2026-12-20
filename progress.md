# progress.md — Fleet Control Station

_Last updated: 2026-12-20 (TB.7 live mapping view and suggested routes)_

## Current phase
Phases 1-3 accepted in simulation; hardware acceptance pending. Phase 0 acceptance: GitHub remote added 2026-12-07; first CI run failed in the Python jobs, fixed in FIX.3 (needs a green run). Phase 4 tasks P4.1-P4.5 done; Phase 4 acceptance needs a real PC and Pi set up from the docs (see Next up).

## In progress
- UI Transformation (session 16) finished: all tasks UI.0-UI.17 done, summary in the section "UI Transformation".
- Task: none open. All MASTER_PROMPT tasks are done in simulation. Next: hardware. Close the blockers, run
  docs/hardware_bringup.md per AGV, then the Phase 4 acceptance (fresh PC + Pi from the docs) and docs/pilot_test_plan.md.
- Notes: Python packages use src/ layout (see decisions). The UI consumes the backend's OpenAPI at /api/v1/openapi.json.
- Notes: in a fresh shell refresh PATH: `$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' +
  [Environment]::GetEnvironmentVariable('Path','User')` (scripts/test.ps1 does this itself).

## Done
- [x] P0.1 Monorepo skeleton, CLAUDE.md, progress.md, LICENSE placeholder, .gitignore, .gitattributes, module READMEs, docs/dev_setup_windows.md
- [x] P0.2 Specs: docs/architecture, serial_protocol, hub_motor_bus, ros_interfaces, route_graph_format, mission_format, traffic_protocol, fleet_api, backend_api
- [x] P0.3a fleet_api: keys, models (v1), MessagePack codec, route graph + mission formats with validation and checksums, safety limits, zenoh session helper, TS generator (ui/src/generated/fleet_api.ts). 46 tests incl. real Zenoh loopback pub/sub + query; ruff + mypy strict clean.
- [x] P0.4 sim/fake_agv: N swerve AGVs on the fleet API (state machine, latched E-stop, control lock + dead-man, limits, mission runner + charge rule, goto, synthetic scan/sonar, health, alarms, events, logs, config put/get with versions + checksums, scheduled faults incl. comm_drop). 23 tests incl. 5 AGVs over real Zenoh; ruff + mypy strict clean.
- [x] P0.3b agv_interfaces: 18 msgs, 7 srvs, 3 actions; colcon build + test pass in the Docker dev container (session 10); also statically checked by scripts/check_ros_interfaces.py.
- [~] P0.5 Dev setup + CI: scripts/setup.ps1, test.ps1 (same checks as CI), sim.ps1, backend.ps1, robot.ps1; .github/workflows/ci.yml (Python on windows+ubuntu, firmware, robot colcon in the dev image); robot/docker dev.Dockerfile + compose.yaml + colcon.sh; .dockerignore. Windows part verified. Dev image + colcon verified in session 10. **Unverified:** CI run (no GitHub remote). UI CI job gets added in P1.6.
- [x] P1.5 Backend skeleton (server/, fcs_server): settings (defaults < TOML < FCS_* env), SQLite + Alembic, argon2 + JWT, roles, Zenoh fleet link, registry with stale/offline, REST /api/v1 (auth, users, agvs, commands, control lock, stop-all, alarms + ack, audit, events), WS /ws/telemetry and /ws/teleop, full audit. 22 tests incl. 9 integration tests with 3 fake AGVs over real Zenoh; repeated 5x, stable. Not yet: Windows service (P4.3), maps/routes/missions/params/logs/video endpoints, TS types from OpenAPI (P1.6).
- [x] P1.1 Arduino firmware — **DONE (sim) – needs hardware test**. firmware/agv_mega (PlatformIO): lib/fcs_protocol (COBS, CRC16-CCITT-FALSE, frames, all 16 messages), lib/fcs_logic (contactor/fault/watchdog logic, config store with required keys, steering maths + zig-zag homing, non-blocking sonar scheduler, safety debounce, lights + tower, MPU9250/INA226 conversions), src/ (non-blocking main loop, AccelStepper, FastLED, I2C sensors, port-K pin-change sonar timing, AVR watchdog 120 ms). 41 native Unity tests (13 protocol, 14 safety, 14 logic incl. homing on a simulated axis) with -Wall -Wextra -Werror; `pio run -e mega` and `-e mega_115200` build with no warnings in our code (RAM 28.7 %, flash 12.3 %); clang-format clean. CI job + test.ps1 step added. Pin map is a proposal (TODO(hardware)).
- [x] P1.7 Map Studio v1 — backend + UI done (sim). Real SLAM needs P1.3/P1.4, and the Phase 1 acceptance (map a floor in Gazebo / on a real AGV, click a goal, AGV reaches it) is still open. **UI (session 8):** Map Studio screen — map list + import (base64 image, resolution, origin) + delete, SLAM start / stop-and-save on a chosen AGV, publish with per-AGV results and activate, navigation goals by clicking (drag = heading) or picking a route node, read-only route-graph overlay. FleetMap gained props (explicit map/version, graph overlay, goal marker, pick callback); the Fleet screen keeps its automatic map. gen:api now uses `--default-non-nullable false` (request fields with server defaults stay optional). Live-tested against the backend + 5 idle fake AGVs: SLAM → hall_main v1 (31 × 21 m) → published to all 5 as active map → Fleet map shows it → pose goal (15, 10) driven → outside-map goal rejected with a clear toast → route graph saved via API shows as overlay → node goal SA1 driven along the route. 7 new UI tests (40 total). **Backend part (session 5):** fleet_api.maps.MapDoc (ROS map_server conventions, 8-bit gray PNG, checksum over meta + image hash, stdlib PNG encoder) + TS types; fake_agv simulated SLAM (map of the hall walls on stop_mapping), map PUT/ACTIVATE, status map_id; backend: migration 0002 (map_versions with the PNG in the DB, doc_versions for route graphs + missions, publications), documents.py (PC-owned versions + checksums, Pillow normalization to 8-bit gray, free-space check of graph nodes and goals against the map, parallel publish with per-AGV results + optional activate), api/plans.py (maps incl. image/import/publish, mapping start/stop that downloads + stores the map, route graphs + missions with validate / versioned save with base_version 409 / publish / force rollback, AGV config listing, navigation goal). Fixed in fake_agv: an older route graph rejected without `force` was still activated (regression test). Tests: fleet_api 51, fake_agv 27, server 34 (11 new: 4 offline, 7 integration over Zenoh); server suite repeated 3x, stable.
- [x] P1.6 Tauri app skeleton (ui/): Vite 8, React 19, TS 5.9 strict, Tailwind 4 + shadcn-style components, Zustand 5, TanStack Query 5, PixiJS 8, Tauri 2.12. Shell (top bar with always-visible STOP ALL, online/alarm counts, live indicator, theme, full screen, login), Fleet Overview (AGV cards with status colour + icon, battery, link, mission, stale age; PixiJS live map with status-coloured footprints, heading, paths, LiDAR scan, map image, zoom/pan/fit, click-select; context panel with pause/resume, soft E-stop, engineer-only release with confirmation, motion enable, speed-limit slider; alarm drawer with suggested fixes + acknowledge, events), Manual Drive (control lock, two joysticks = dead-man, WASD/QE, gamepad LB/RB, drive/crab/spin presets, ≤ 0.3 m/s, 20 Hz /ws/teleop, E-STOP, mini-map), shortcuts (Space pause, Esc E-stop), native tray + notifications + `--kiosk`, strict CSP. Types generated from fleet_api (tsgen) and the backend OpenAPI (`python -m fcs_server.openapi` → ui/openapi.json → openapi-typescript; server test keeps it current). 33 Vitest tests; tsc + ESLint (strict type-checked) clean; `vite build` OK; `tauri build --debug --no-bundle` builds and the exe opens its window. Live-tested in the browser against the backend + 5 fake AGVs: login, live cards/map/alarms, E-stop → release with confirmation (no auto-resume), manual control take/release. Fixed during the live test: map markers too small to see / no re-fit on resize; alarm list refetched on every alarm heartbeat (reducer now only reacts to real changes, test added). Not verified: driving with joystick/gamepad by hand (logic unit-tested, teleop path covered by backend integration tests), `.msi` bundling (P4.3).
- [x] P1.2 agv_base_driver — **DONE (sim) – needs hardware test**. robot/agv_base_driver (ament_python): protocol.py (Python mirror of lib/fcs_protocol; 3 golden frames asserted on both sides, firmware test added), mega_config.py (27 keys + config CRC; test compares with fcs_config.cpp), arduino_link.py (HELLO -> CONFIG -> READY, 20 Hz heartbeat, steering targets re-sent at 10 Hz, protocol-mismatch / rejected-config FAULT, status-timeout and Mega-reset re-handshake, enable request dropped when the Mega opens the contactor = no auto-resume), mock_arduino.py, hub_motor_bus.py (interface + mock + M0601 stub TODO(hardware)), swerve.py (IK with wheel flip in the steering range, FK, alignment scale), core.py (teleop 300 ms / cmd_vel 500 ms timeouts -> zero wheels, fleet_api.limits clamp, per-wheel speed cap, accel + yaw-accel ramps, alignment scaling), odometry.py, driver.py (ROS-free cycle), node.py (topics/services/params per docs/ros_interfaces.md, /diagnostics), config + launch. 59 pytest tests on Windows (ruff + mypy strict via robot/ruff.toml + robot/mypy.ini, added to test.ps1 + CI); colcon build + test in the container 63 tests, 0 failures; launch smoke test with mock hardware: 50 Hz odom, enable -> 0.3 m/s for 4 s -> 1.03 m, stops on cmd timeout. Real M0601 bus and serial port untested.
- [x] P1.3 agv_bringup + agv_navigation + Pi image — **DONE (sim) – needs hardware test**. agv_navigation: EKF (wheel vx/vy/wz + gyro z, 2D), slam_toolbox online async (0.05 m), AMCL OmniMotionModel + map_server, Nav2 Jazzy with MPPI Omni (0.5 m/s, 0.44 m/s^2, 1 rad/s), NavFn, velocity smoother, collision monitor (stop + slow zones from LiDAR and 8 sonars), RangeSensorLayer with all 8 sonars; launch nests params under /agv_<id>/ (params.py, `<robot_namespace>` placeholder) with namespaced TF; slam_toolbox under its own lifecycle manager. agv_bringup: URDF/xacro (chassis, modules, casters, laser, imu, 8 sonars, 2 cameras; mounting TODO(hardware) as launch args), rplidar_ros A2M12, agv.launch.py (sim:=true -> mock hardware + sim_scan), sim_scan (2D raycast world, worlds/hall.yaml), sim_nav_check (goal-driving acceptance). Pi: robot/docker/pi.Dockerfile (arm64, multi-stage), pi_entrypoint.sh, pi.compose.yaml, deploy/pi/99-fcs-agv.rules, `robot.ps1 pi-image`. Tests: Windows 78 (59 + 13 + 6; limits in nav2.yaml checked against fleet_api.limits, sonar yaws vs Mega defaults), container colcon 82 tests 0 failures; `robot.ps1 sim-nav` (rmw_zenoh, SLAM): 3/3 goals reached (errors 0.07/0.09/0.08 m, incl. one behind a rack), max speed 0.47 m/s, 20 x 20 m map built. Found while testing: slam_toolbox (Jazzy) stays unconfigured without a lifecycle manager and publishes on absolute /map by default; Nav2 collision monitor treats a +inf sonar Range as an invalid source and stops the robot (base driver now sends max_range for no echo on the Range topics). MPPI ran at 7–10 Hz instead of 20 Hz in the Windows container: measure on the Pi 5.
- [x] P1.4 agv_agent — **DONE (sim) – needs hardware test**. robot/agv_agent: core.py (state machine BOOTING/HOMING/IDLE/RUNNING_MISSION/MANUAL/PAUSED/ESTOP/FAULT; fake_agv command semantics; soft E-stop latches and is accepted while booting; Mega stop conditions, lost base driver, silent LiDAR, motor faults -> ESTOP/FAULT, navigation cancelled, never re-enabled; control lock + 300 ms dead-man + manual clamp; alarms from Mega fault bits + agent codes via fleet_api.faults; events for every command/state change), config_store.py (persistent, atomic, versions/rollback, checksums), bridge.py (Zenoh: status 10 Hz, scan 5, sonar 4, info/path/health 1 Hz, alarms re-sent 10 s, live logs, cmd/config/logs/video queryables, teleop, STOP ALL, liveliness), node.py (base driver services, Nav2 NavigateToPose with bt_navigator lifecycle gate, cmd_vel_teleop, SpeedLimit, TF pose, AMCL score, initial pose from the last saved pose, ROS AgvStatus for the Mega heartbeat), nav_supervisor.py (navigation launch as child process: slam/localization/odom_only), maps.py (SLAM OccupancyGrid -> MapDoc -> map_server files), system_health.py. New agv_interfaces/BaseStatus (base driver 10 Hz). Namespace now /agv_<2-digit id> as docs/fleet_api.md defines (agv_navigation.params uses fleet_api.keys). Backend: start/stop_mapping and self_test use the config timeout (SLOW_COMMANDS). Tests: agent 27 on Windows (incl. real Zenoh loopback), container colcon 109 tests 0 failures; `robot.ps1 sim-agent` (fleet API only): boot without map -> SLAM -> goal 0.09 m -> teleop + dead-man -> map saved/downloaded -> AMCL goal 0.06 m -> STOP ALL latch/release; `robot.ps1 sim-serve` + Windows backend + scripts/agent_backend_e2e.py: same flow over REST (31 audit entries); UI in the browser: map from SLAM shown, goal clicked in Map Studio, AGV reached it (0.04 m). Found while testing: Nav2's action server exists before bt_navigator is active (goals rejected) -> readiness from lifecycle state; localization score must reset per navigation run; MPPI overshot a goal by ~1.3 m and came back (loop at 7–10 Hz in the Windows container) -> measure/tune on the Pi 5.
- [x] P4.5 Documentation:
  - **docs/operator_manual.md**: safety, roles, screens and status colours, missions, manual drive, a recovery table per situation, Replay, end of shift.
  - **docs/engineer_guide.md**: the system on one page, PC and AGV install, site commissioning in order (roster, map, route graph with passing / lock-zone rules, docks, missions, detection rules, calibration order), day-to-day engineer actions and a recovery matrix from the P4.1 scenarios, parameters, updates, backups, safety rules, troubleshooting.
  - **docs/hardware_bringup.md**: per-AGV checklist with sign-offs. It covers the facts to collect (the open blockers), inspection, the Arduino bench test, Pi/software, a safety-chain sign-off mapped to the hard safety rules, motion/localization, calibration, cameras, docking, network, and release to the fleet.
  - **docs/pilot_test_plan.md**: 3 AGVs over two weeks. Entry criteria; cases A safety, B missions/traffic, C failures on the real fleet, D PC off + catch-up, E operations, F endurance; metrics with exit targets; daily routine; incident handling; exit criteria.
  - docs/README.md index.

  Gaps found while writing the docs and fixed (the manuals had to describe them):
  1. the Missions screen (P4.5a, separate commit);
  2. no "Clear faults" / "Home steering" in the app, so recovery from a bumper stop, an Arduino link loss or a Pi reboot needed the API. They are now in the AGV side panel for engineers, with a recovery hint (test);
  3. Manual Drive still said "camera feed comes with Phase 2". It now shows the AGV's live cameras;
  4. **deployment bug:** on a real AGV the fleet API listened on a random port, so a PC without multicast could not reach it with `zenoh_connect`. The Pi stack now listens on `tcp/0.0.0.0:7447` (`FLEET_API_LISTEN` in `/opt/fcs/.env`; entrypoint, compose and setup.sh). The Pi image was rebuilt (`scripts/robot.ps1 pi-image`, 14.5 min, `robot/docker/out/agv-pi.tar` 880 MB, arm64) and checked under emulation: the entrypoint passes `zenoh_listen:=tcp/0.0.0.0:7447`, the image carries this session's code (journal, PC instance id, inside-zone lock priority), the stack in sim mode listens on 7447, and a Windows client with only `zenoh_connect` (no multicast) received AGV 3's status.

  Tests: UI 99 (+3 recovery panel); all Windows checks pass. The documents were checked against the code (labels, alarm codes, limits, timeouts, file locations); a run-through on real hardware is the Phase 4 acceptance.
- [x] P4.5a Missions screen (gap found while preparing P4.5: the spec's screen 5 was still a placeholder, so operators could not build, start or follow missions in the app; the backend and AGVs already supported it).
  - Mission list; a step editor (all six step types, node pickers from the route graph, payload flag, signal timeout, a charge-when-low rule).
  - Local checks plus server validation against the route graph; versioned save with optimistic locking (engineer).
  - Publish to selected AGVs, showing the version stored on each AGV and "older than the PC" (engineer).
  - Start / pause / resume / cancel and signals for "wait for signal" steps (operator); live progress per AGV.

  Found in the browser: several quick edits (adding three steps) kept only the last; edits are now functional state updates, with a regression test.

  Checked in the browser against 3 fake AGVs: created pilot_loop (go to SA1, wait, go to SA3, loop), validated against demo_hall, saved v1, published to AGV-01 (shown as stored v1), started (step 1 running -> step 2 waiting), then pause, resume and cancel were each reflected live.

  Tests: UI 96 (+3 Missions behaviour, +1 axe screen, +3 logic).
- [x] P4.4 UI polish: empty/loading states, accessibility, performance with 10 AGVs at 10 Hz. ui/README.md documents it.
  - **Performance.** The backend sends one telemetry frame per AGV per tick, and every frame was a store update and a re-render of the whole Fleet screen. A render-budget test (`src/perf.test.tsx`: real TelemetrySocket, 10 AGVs x 10 bursts) measured 101 commits and 1010 card renders per second. Fixes:
    - `TelemetrySocket` batches frames into one store update every 50 ms (a timer, so it also drains in a hidden window);
    - `AgvCard` is memoized with a stable select handler;
    - the top bar subscribes to counts only;
    - `useAgvRoster()` (ids/names/online) for the alarm drawer, Map Studio and the route editor.

    Now 10 commits and 100 card renders (each card once per burst, only when its AGV changed); one AGV's status re-renders one card. In the browser with 10 fake AGVs at 10 Hz the card list DOM changed once in 5 s (only when shown values changed).
  - **States.** Shared `LoadingState` / `EmptyState` / `ErrorState` and `queryState()` on Fleet, Map Studio, Diagnostics (health, faults, logs, events, AGV list), Tuning, Settings (roster, rules, users), Replay and the alarm drawer. The alarm drawer used to say "No active alarms" while loading or when the request failed; it now shows loading or an error with Retry. A connection banner appears while the backend link is down: values stay on screen marked stale, and AGVs keep working. Checked in the browser by stopping and restarting the backend: banner shown, cards stale, recovered by itself.
  - **Accessibility.** `src/a11y.test.tsx` runs axe-core on all 9 screens plus the shell, with 0 violations. Fixed:
    - a tablist without tabs (Map Studio);
    - heading order: every screen has an h1 (visually hidden), card titles are h2;
    - empty table headers (Settings).

    Also added: a "Skip to content" link, a global `:focus-visible` outline (hand-styled buttons had none), and `prefers-reduced-motion`. Status colours are per theme for WCAG AA text contrast: light-theme status text was 2.2-3.8:1 and is now 4.3-7.6:1; dark-theme offline grey went from 3.6 to 6.9:1. Warning/success buttons use white text in the light theme.

  Tests: UI 89 (+9 axe, +1 render budget); all Windows checks pass; `vite build` OK.

  Not verified here: frame rate and focus outline on screen (the Browser pane was hidden, so the page had no focus and no frames); a screen-reader walkthrough (NVDA/Narrator).
- [x] P4.3 Packaging, Pi setup, backup and restore — **DONE (built + checked here) – needs install on a real PC and Pi**. deploy/README.md is the runbook. Contents:
  - **Frozen backend** (`deploy/common/fcs-backend.spec`, PyInstaller, one folder): the `fcs-backend[.exe]` executable has the commands `run|backup|restore|service` (same as `fcs-server`). One folder, not one file: a one-file build runs as a launcher plus a child process, which the Windows service manager cannot control (found in the smoke test: killing the launcher left the child running).
  - **Windows .msi** (`deploy/windows/build.ps1`):
    - PyInstaller, then `tauri build` with `ui/src-tauri/tauri.installer.conf.json`. That file adds the WiX fragment `wix/backend-service.wxs` (the exe plus native ServiceInstall/ServiceControl) and installs `_internal/` as resources. The plain `tauri dev` / `tauri build` do not need a backend build.
    - Service `FCSBackend`: auto start, LocalSystem; started on install, stopped on upgrade and uninstall, removed on uninstall.
    - `service.py`: pywin32 host; files in `%ProgramData%\FCS` (config written with defaults on the first start, data, rotating log).
    - Built here: `Fleet Control Station_0.1.0_x64_en-US.msi`, 53 MB, 237 files. Its ServiceInstall/ServiceControl tables were checked with msilib.
  - **Linux .deb** (`deploy/linux/build_deb.sh`): `/opt/fcs/backend`, `/etc/fcs/fcs_server.toml` (conffile), a systemd unit (user `fcs`, hardened), postinst/prerm/postrm. Built and checked in the Ubuntu 24.04 container:
    - apt install creates the user and `/var/lib/fcs-server`;
    - the backend runs as `fcs` and `/health` answers; a backup is written;
    - remove keeps the data; purge deletes it.
    - The desktop app .deb comes from Tauri (`--bundles deb`, CI).
  - **Pi** (`deploy/pi/setup.sh`, idempotent, `--dry-run`):
    - packages: Docker CE from Docker's apt repository, chrony; user groups docker and dialout;
    - udev rules; boot config `dtparam=pciex1_gen=3` and `dtparam=watchdog=on`, plus the systemd RuntimeWatchdog;
    - HailoRT from the given .debs; NTP from the PC (`--pc-ntp`); NetworkManager profiles;
    - `/var/lib/fcs` and `/opt/fcs` (compose + .env); devices not connected yet are left out of compose;
    - `docker load` or pull, then `compose up -d` (restarts at boot).
  - **Backup/restore:**
    - PC: `backup.py`. The zip holds the database (SQLite online backup, safe while running), the JWT secret, the config and a manifest with SHA-256 per file. CLI `fcs-server backup|restore`, `GET /api/v1/admin/backup` (admin, audited) and a Settings > Backup card.
    - Restore refuses damaged backups, a newer schema and a running backend (port check, `--port`). If a file is still open it rolls back with "Nothing changed". Replaced files are kept in `data/pre-restore-<time>/`.
    - AGV: `deploy/pi/backup.sh` (config, maps, .env; journal only with `--with-journal`) and `restore.sh` (checksum check; stops and starts the stack; keeps the previous data).
  - **CI:**
    - fixed an invalid last line in ci.yml (`working-directory: ui: ...`); the workflow could not have parsed (CI has never run);
    - new `package` job (Windows .msi, Linux backend + app .debs, artifacts).

  Found while testing:
  - the deb's version had a `\r` from a CRLF checkout of pyproject.toml (broken file name and control Version);
  - PowerShell 5.1 turned PyInstaller's stderr into a terminating error;
  - restore checked the configured port while the backend ran on another, and crashed on the open database (now refused cleanly);
  - `bash` in PowerShell is the WSL launcher (the scripts tests now use Git's bash).

  Tests: server backup 4 (download admin-only and audited, CLI round trip onto a second PC with migration, refusals, rollback on an open database), scripts 5 (setup dry run and argument checks, AGV backup/restore round trip with a checksum failure). Smoke test of the frozen exe: run + health, backup, restore refusals, restore when stopped, service entry reaches the pywin32 dispatcher. All Windows checks pass.

  Not verified here (needs admin / hardware):
  - installing the .msi and the service actually starting under the service manager;
  - setup.sh on a real Pi 5 (Docker repository, Hailo .debs, watchdog, devices);
  - the Tauri .deb (CI only);
  - code signing of the .msi (none yet: SmartScreen will warn).
- [x] P4.2 Log upload, sync after reconnect, replay — **DONE (sim) – needs hardware test**. Contents:
  - **AGV journal** (`fleet_api.journal`, shared by agv_agent and fake_agv). Every event, every log record >= `journal_min_level` (info) and a track sample (pose, state, speed, battery, map, mission step) are journaled: every 1 s while moving, every 10 s standing, and at every state change.
    - Stored on the AGV's own disk (`/data/journal`) as 4 MB JSON-lines segments, 200 MB in total.
    - Has a `journal_id`; a torn last line after a power cut is skipped; the newest 5000 records are cached in memory.
    - Recorded with or without a PC.
  - **Fleet API:** new queryable `fcs/agv/<id>/journal` (`JournalQuery` after_seq -> `JournalChunk`). The bridge serves it without the agent lock, so the 20 Hz loop is never delayed.
  - **Backend:**
    - Migration 0003: `journal_cursors`, `track_points`, `agv_logs`, and an events (agv_id, ts) index.
    - `sync.py`: every 5 s per online AGV, and at once when one comes online, it reads the records after the stored cursor. Records and the cursor are written in one transaction.
    - A new journal id restarts the cursor at 0; records rotated out before upload are counted and noted.
    - Events that also arrived live are stored once. State changes from the journal go to the audit log, so changes made with the PC off are audited (rule 8).
    - Track points and AGV logs are kept 30 days.
    - API: `GET /replay` (window <= 24 h; thinned to 5000 points per AGV, state changes kept) and `GET /journal/sync`.
    - `/logs` and the export now read the uploaded journal, so they also work for an offline AGV; before an AGV's first upload they still query it live.
  - **fake_agv:** journals like the agent (`--journal-dir`, default a temp folder).
  - **UI Replay screen** (nav "Replay"):
    - window presets (15 min .. 24 h) or a from/to pick;
    - play/pause, 1x/10x/60x/300x, a time slider;
    - FleetMap draws the recorded AGVs with trails (new `replay` prop);
    - side panel: AGVs at the replay time (state, speed, battery, mission step), events of the last 2 min (click jumps), upload status per AGV (last upload, records behind, lost).

  Tests:
  - fleet_api journal 6 (rotation, restart, torn line, lost meta, recorder, codec);
  - agent: bridge journal over Zenoh, journal sampling;
  - server 4, including fake AGVs recording with no backend; the backend starts and uploads the missed track and the bumper FAULT event (also into the audit log); then it is stopped, restarted, and continues from its cursor with no duplicates;
  - UI replayLogic 5.

  All Windows checks pass; container 216 tests, 0 failures. Checked in the browser against 3 fake AGVs: the window loaded (3 AGVs, 165 points, 21 events), playback at 10x moved the AGVs along their trails, the panels matched, no console errors.

  Limits:
  - AGV clocks must be roughly right (records carry the AGV's wall time; NTP on the Pi is a P4.3 setup item).
  - Only the agent's own logs are journaled, not Nav2's or the base driver's.
  - No video/detection replay.
- [x] P4.1 Failure-injection tests — **DONE (sim) – needs hardware test**. sim/scenarios/fcs_scenarios/faults.py on the P3.7 world, which gained:
  - a Mega model: Pi heartbeat watchdog 0.2 s, contactor, latched HEARTBEAT-LOST, USB link state;
  - Wi-Fi loss per AGV (no peer messages, no PC);
  - a Pi reboot (new AgentCore from the same config store) and a hung agent (a stale peer);
  - a PC with backend instance ids, and manual drive.

  Scenarios (all with 0 collisions, 0 zone conflicts, 0 protective-field trips, and recovery: every AGV reaches a station and none stands > 180 s in the 300 s after):
  - wifi-one / wifi-all: 60 s cut. The cut AGVs take no zone; the others take none while the cut one is stale. Missions keep running.
  - pc-off-on: PC killed during manual drive. The AGV stops in 0.8 s and its control lock ends ~10 s after the last heartbeat. The dead session is refused, and the restarted PC (new instance) takes control. Missions stay RUNNING_MISSION throughout.
  - pi-reboot: Pi reboots inside aisle zone M for 45 s while another AGV wants M. Nobody is granted M; the AGV boots straight into FAULT and stays put until clear + enable + start; then it leaves M first.
  - arduino-disconnect: 15 s USB loss while driving. Stops in 0.25 s, FAULT + ARDUINO-LINK; still FAULT and not moving 30 s after the link returns; clear + enable + resume continues the mission.
  - stale-peer: a parked AGV hangs beside an intersection. No grant for 30 s, then the shuttles continue.

  wifi-one and pi-reboot also pass with 20 % message loss. The 8 h soak result is unchanged (843/843/722 stations, 0 collisions, longest standstill 14 s).

  Bugs found and fixed:
  1. **Zone safety (rule 7):** an AGV that rebooted inside a zone came back fresh without its lock, so the zone looked free. Without the fix the scenario granted M to a second AGV (6461 ticks with two AGVs in M). Now a fresh peer's footprint in a zone blocks grants, and an AGV standing in a zone it does not hold acks nobody for it.
  2. **Deadlock after that fix:** the rebooted AGV yielded the next zone of its way out to the AGV waiting for its zone. Lock priority is now: standing inside a lock zone > loaded > lower id.
  3. **Boot:** after a Pi reboot the Mega's latched HEARTBEAT-LOST kept the agent in BOOTING for 90 s, and BOOTING refuses CLEAR_FAULTS. Boot now completes into FAULT once the base driver and Nav2 are up.
  4. **Control lock after a PC restart:** backend control locks are in memory, so after a restart no one could take control (the AGV still held the dead session). `PcHeartbeat.instance_id` (new per backend start) is now sent; the agent drops manual control when the granting instance is silent for `control_pc_timeout_s` (10 s). Only manual control depends on the PC heartbeat.

  Also fixed: fleet_api ruff (line length) in the P3.7 formats.py change, which test.ps1 had flagged. Tests: scenarios 21 (6 faults + 2 with loss), agent +3, traffic +1, all Windows checks green, Docker container 214 tests 0 failures.

  Limits: Wi-Fi loss is all-or-nothing per AGV (no one-way partitions); the PC is modelled by heartbeats and commands only.
- [x] P3.7 Scenario tests — **DONE (sim) – needs hardware test**. New sim/scenarios (fcs_scenarios): the real AgentCore (agv_route + agv_traffic) of N AGVs in one process on kinematic swerve AGVs that see each other. It has no ROS, no Zenoh and no PC: missions run from AGV storage. The world gives:
  - a controller with 0.44 m/s² accel/brake, a slow-AGV speed cap and breakdowns;
  - a rectangular protective field (0.5 m) whose trips are counted; every scenario requires 0;
  - all-to-all peer messages with optional loss;
  - scripted people seen by the front camera, so the detection rules act on them.

  Scenarios, all passing, also with 20 % message loss:
  - intersection: never both in zone Z;
  - overtake in a 3.6 m passing lane: 0.30 m beside, the fast AGV arrives first;
  - queue in a 1.2 m lane: order kept;
  - breakdown in a passing lane: passed after 10 s;
  - breakdown in a narrow lane: TRAFFIC-BLOCKED after 60 s, the follower backs out and takes the bypass;
  - person: slow, then DETECTION-STOP at 2.2 m, continues after the person leaves.

  **Phase 3 acceptance:** `python -m fcs_scenarios soak --hours 8`, 3 AGVs on mission loops with no PC. Result: 28 800 s, 0 collisions, 0 zone conflicts, 0 field trips, min gap 1.75 m, longest standstill 14 s, 843/843/722 stations reached (~4 min wall time).

  Tests: scenarios 12 (in test.ps1 -Only robot, ruff + mypy strict), agv_traffic 13, agv_route 27, fleet_api test extended; container 210 / 0 failures.

  Bugs found by the scenarios and fixed:
  - **Passing was allowed on lanes ≥ 1.8 m, but the 0.4 m offset there leaves the footprints overlapping.** Now passing needs the passer at the lane edge to keep `overtake_lateral_clearance_m` 0.3 m beside the centred leader: `overtake_min_width_m` 3.6 (agv_traffic + agv_route), new `overtake_side_margin_m`, docs/UI text updated.
  - Following lost a leader that drove straight on past our lane end onto a lane off our route (we turn there). It is now followed with `follow_gap_off_route_m` 0.7 m, smaller than the 1.5 m gap so that a peer parked past a junction cannot block it forever.
  - Rerouting a queued AGV failed with "not on the route graph": its own lane was blocked. Board.blocked_toward now lets the planner leave a blocked two-way lane by the end away from the blockage.
  - A two-way narrow lane without a lock zone lets opposing AGVs meet head-on and deadlock (seen in the first soak). Route-graph validation now warns about it; the soak hall uses a one-way loop and an aisle zone.

  Limits: idealised kinematics (no tracking error or localisation noise); partitions / stale peers belong to P4.1; the Gazebo/Nav2 runs are still those of P3.3.
- [x] P3.6 Tuning and calibration, parameter versions and rollback, roles — **DONE (sim) – needs hardware test**.
  - **Catalog** (fleet_api.params): 26 tunable parameters with unit, range, default and target (steering offsets and range -> Mega keys, wheel diameter / track, hub motor gains (TODO(hardware)), odometry scales, gyro bias, LiDAR mounting, camera intrinsics); `ParamSet` document (config kind `params`, doc `tuning`). Speed/accel limits are deliberately not tunable here (rule 6).
  - **Versions on the PC** (doc_versions, kind params, doc `agv_<id>`): `PUT /agvs/{id}/params` (engineer, base_version -> 409), `POST /agvs/{id}/params/rollback` (old values as a new version with based_on), versions with the parameters each changed; replies list live vs after-restart changes; all audited.
  - **On the AGV**: the agent stores the set, sets live base driver parameters via `base_driver/set_parameters` (base driver validates again, refuses non-live names), updates camera FOV for detection bearings; agv.launch.py reads the stored set at start (agv_bringup.tuning) for URDF/base/Mega values.
  - **Wizards** (agv_agent/calibration.py, command `calibrate`, engineer, inside manual control with the control lock): imu_bias, odometry_linear (tape or LiDAR wall reference), odometry_angular (gyro), lidar_offset (wall fit), steering_zero (creep + measurements), motor_step (rise/overshoot/steady error), camera_intrinsics (checkerboard, OpenCV, vision node services camera_<name>/calib_*). Motion via teleop path (manual limit, timeouts, Mega chain, detection rules), capped 0.2 m/s / 0.3 rad/s, stops on lost keepalive (1 s), leaving manual, cancel. Status polls are not audited.
  - **Roles across API and UI**: server/tests/test_roles.py classifies every route (a new route fails until classified), checks it against its dependencies and calls each one with lower roles (403); command roles checked against the documented table. UI: one table (ui/src/api/permissions.ts, `useCan`) used by every screen; Settings gained Users and roles (admin: add, role, disable, delete).
  - **Sim**: base driver mock errors (`sim_encoder_scale`, `sim_gyro_bias_rad_s`) and `sim/truth_odom`; sim_scan follows the truth; launch arg `sim_lidar_yaw_error_rad`; mock hub motor speed loop uses kp; sim_serve START_POSE / SIM_ARGS (robot.ps1 -StartPose / -SimArgs).
  - **UI**: Tuning screen (AGV picker, parameter table by group with live/restart marks and range checks, save as next version with note, version history with rollback; wizards with take/release control, prompts, inputs, live line plot / LiDAR wall plot, result, proposal -> draft).

  Tests: fleet_api 58 (catalog 3); server 49 (params flow, role policy for 60 routes); agent 61 (calibration 13 against a simulated robot with injected errors); base driver (gains, encoder error, odometry scales); bringup tuning loader 2; vision camera calibration 2 (container); UI 74 (tuning logic, role table); container 207 / 0 failures.

  Simulated check (`scripts/tuning_backend_e2e.py`, one AGV 4 m before a wall, encoder x1.05, gyro bias 0.01 rad/s, LiDAR yaw error 2.0°):
  - LiDAR wall angle -2.01°, gyro bias 0.00995 rad/s, linear scale x0.950–0.953, angular x0.9525 (expected 1/1.05 = 0.9524); after saving, a second 1 m run gives ratio 0.998 (live apply works);
  - camera fx 1000.9 / fy 1001.3 px (true 1000), reprojection 0.08 px; motor step and steering wizards complete;
  - rollback restores the earlier values as a new version and re-applies them live; audit has set_params, rollback_params, publish_params, calibrate;
  - after a restart the stored LiDAR yaw is in the robot description (wall angle 0.00°) and the stored gyro bias leaves a residual of 0;
  - Tuning screen checked in the browser as admin (parameters, IMU wizard live, proposal) and as operator (read-only, wizards disabled); Settings users card as admin.
  - Found: a stop rule left on the sim AGV from the P3.5 check held the wizard silently; the wizard now says so and the e2e clears rules first.

  Open: hub motor gains reach the real motors only once the M0601 protocol is known; Mega home offset sign and the steering range need a measured wheel; camera intrinsics with a real C260 and printed board.
- [x] P3.5 Detection rules — **DONE (sim) – needs hardware test**.
  - **Format:** fleet_api.formats.DetectionRules / DetectionRule (name, class, zone ahead/behind/left/right/any, within_m <= 20, action slow + speed (0.05–0.5) / stop / alarm, min_score, hold_s); stored on every AGV (config kind detection_rules, doc `site`); new fault codes DETECTION-STOP, DETECTION-ALARM.
  - **Engine on the AGV** (agv_agent/detection_rules.py, ROS-free):
    - bearing from the camera mounting and field of view;
    - range from the LiDAR returns inside the box's bearing window (fusion; 20th percentile), else the pinhole model with assumed object heights;
    - zone from the bearing; effects last hold_s after the last match; stale camera data (> 1 s) is ignored.
  - **Effects** only add restrictions:
    - slow lowers the route speed limit and caps teleop;
    - stop holds route following and docking (waiting, continues by itself once clear), cancels a free goal and sends it again once clear, zeroes teleop, raises DETECTION-STOP;
    - alarm raises DETECTION-ALARM; rule changes are events (audited).
  - **Annotated detections:** detections sent to the PC now carry the estimated range_m.
  - **Backend:** `GET/PUT /api/v1/fleet/detection-rules` (engineer; validated, increasing version, published to every known AGV, audited).
  - **UI:** the Settings screen is no longer a placeholder: site roster card (ids, out of service, publish) and detection rules editor (table, live validation, publish with per-AGV results).
  - **Dev:** the dev container now mounts the live fleet_api source over the installed copy (no image rebuild after model changes).

  Tests:
  - engine 4 (bearing/range/fusion, zones, slow/stop/alarm/hold/staleness/score, validation);
  - agent 47 (route capped and held then continued; free goal re-sent; teleop capped);
  - server rules test; UI 67 (rule validation, id lists, results);
  - container 188 / 0 failures.

  Simulated check (`scripts/rules_backend_e2e.py`, sim-serve -Count 2, mock cameras keep seeing a person):
  - slow rule 0.15 m/s -> max speed 0.144 m/s while driving;
  - stop rule -> 0.000 m moved in 3 s, mission waiting, DETECTION-STOP; rules removed -> arrived at K (0.03 m);
  - Settings screen checked in the browser (validation blocks an over-limit speed, publish -> both AGVs 'stored').

  Open: real camera FOV / mounting and per-class heights (TODO(hardware)); the side of a person for overtaking still uses 'any person'.
- [x] P3.4 Battery management and auto-docking — **DONE (sim) – needs hardware test**.
  - **Charger reservation:** agv_route ClaimCharger reserves a charger/dock through the agv_traffic lock protocol (`dock:<node>`, nearest free one first, next one after 5 s), so two AGVs never head for the same charger.
  - **Docking:** a dock is driven over the lanes to its staging pose (0.7 m before the dock node at the dock speed). The Nav2 docking server (opennav_docking SimpleChargingDock, already in the image; its cmd_vel goes through the smoother and the collision monitor) then docks on the marker. Charging is detected from the battery current.
  - **Dock marker:** new agv_navigation `dock_marker` node — a LiDAR detector for a free-standing flat plate of known width that publishes `detected_dock_pose`. It searches ahead of the base using the TF mount, since the RPLIDAR is turned by π.
  - **Undock:** happens before the next motion and frees the charger reservation. Charger nodes count as docked when the AGV stands on them.
  - **charge_until_pct:** reserves the nearest free charger and goes there when the AGV is not on one already. CHARGE-FAILED is raised when the AGV sits at the charger without charging current; DOCK-FAILED / CHARGE-FAILED are new fault codes.
  - **Battery policy** (agv_route.battery, agent params `auto_charge*`, `min_start_pct`): an idle AGV below 25 % charges by itself to 80 % and stays docked. This needs motion enabled and 60 s without any state change or operator command, so it never drives off right after an E-stop release, fault or manual control. A failed run waits for clear_faults instead of retrying. Below 10 %, missions are refused except goals at a charger. goto_pose is refused while docked.
  - **Simulation:** 2D world `docks` (marker plate + contact area; hall dock at (5, 15) facing north); sim_scan publishes `sim/dock_contact`; the mock Mega gets a SimBattery (drain with time and speed, 30 %/min charging on contact); `robot.ps1 sim-serve -Battery N`.

  Tests:
  - agv_route 26 (staging, docking, charging, undock + release, busy charger -> next one, no free charger, dock failure, CHARGE-FAILED, battery policy);
  - agent 41 (auto-charge after the quiet minute; no auto-charge after an E-stop release; low-battery refusals);
  - marker detector 3 (pose, walls / wrong widths / far / attached rejected, backwards LiDAR);
  - sim battery 2;
  - world docks;
  - nav2 docking config vs route staging, sonar stop distance and the collision-monitor stop zone;
  - container 182 / 0 failures.

  Simulated check (`scripts/battery_backend_e2e.py`, sim-serve -Count 2 -Battery 22):
  - auto-charge started exactly after the quiet minute at 21.9 %;
  - lanes to the staging pose, then docking on the LiDAR marker;
  - CHARGING at 5 A with the AGV 0.09 m from the dock pose (localization frame); charged to 80 % (237 s) and stayed docked;
  - goto A undocked first, released the dock and drove back (0.09 m).

  Found while testing:
  - the docking actions live in nav2_msgs in Jazzy (not a separate msgs package);
  - the marker search looked behind the AGV because the LiDAR is mounted backwards;
  - the route's zone-release sweep released the charger reservation (reservations are now skipped);
  - the bridge detections test raced the new Zenoh subscription (now publishes until it arrives).

  Not simulated: the dock geometry and contacts in Gazebo; dock marker plate design (see blockers).
- [x] P3.3 agv_traffic — **DONE (sim) – needs hardware test**. New pure-Python package robot/agv_traffic (PeerTraffic = agv_route's TrafficPort), run in-process by agv_agent. The node carries agv_interfaces PeerState on /fleet/peers (10 Hz) and ZoneLockRequest/Grant/Release on /fleet/locks/* between AGVs (rmw_zenoh, no PC). Contents:
  - **peer table:** fresh / stale / gone by local receive time; gone peers keep blocking what they held / requested / stood in.
  - **decentralised zone locks:** whole chains, 2 Hz renewals with increasing seq, one ack per zone (loaded first, then lower id), grant rules 1–6 of traffic_protocol.md §2. Plus: never grant while acking a higher-priority requester; grant only chains the route asked for within 0.2 s; nothing without a site roster; no OFFLINE message while standing in a held zone.
  - **following:** v <= sqrt(2·0.44·(gap − 1.5 m)) behind a leader in our lane or the next lane within 3 m.
  - **leader-stopped time:** feeds agv_route's TRAFFIC-BLOCKED + reroute after 60 s.
  - **overtake state machine:** REQUESTING → NOTIFYING → SHIFTING → PASSING → MERGING → DONE / ABORTING; `pass:<lane>` corridor lock, triggers 10 s stopped / 30 % slower for 5 s, allowed only on passing lanes >= 1.8 m with room to merge, no oncoming peer, no person seen in 1.5 s; 10 s retry wait after an abort. The AGV being passed holds its speed.
  - **site roster:** fleet_api.formats.Roster; stored on the AGV (config kind roster, doc id `site`); backend `GET/PUT /api/v1/fleet/roster` publishes it to the AGVs (audited); agent/launch fallback param `roster` (sim_serve passes 1..N, peer mode for N > 1); TRAFFIC-UNKNOWN-PEER for ids outside it.

  agv_route fix found in the sim check — stop line and release now use the zone's area:
  - The stop line was 0.5 m before the zone lane's start node, measured at the AGV centre. That left the AGV standing inside the corridor of a crossing zone lane (lane half width 0.6 m + footprint 0.45 m).
  - Now the stop line is the last point where the footprint stays `lock_stop_distance_m` clear of every lane corridor of the chain.
  - Release happens only once the footprint is `lock_release_margin_m` outside the corridors.

  Tests:
  - agv_traffic 11, including randomized mutual exclusion: 18 runs, 3 AGVs, delays up to 0.4 s, up to 30 % loss, never two holders;
  - agent 39 (two full agents take turns in a zone; roster from the PC);
  - server roster test;
  - container 167 / 0 failures.

  Simulated check (`scripts/mission_backend_e2e.py`, sim-serve -Count 2, peer mode, roster published from the PC):
  - AGV-01 -> S and AGV-02 -> T at the same time both cross zone X: AGV-02 held it 1.1–39.5 s, AGV-01 waited at its stop line and held it 39.5–61.0 s;
  - 0 samples with both footprints in the zone, the AGVs never closer than 2.03 m;
  - then the 2-loop shuttle through zone X (152 s) and pause/resume passed; 143 audit entries.

  Also fixed:
  - pytest 7 in the container ran a test helper named `setup` as a nose module hook (renamed);
  - the detections bridge test waited a fixed 0.3 s for Zenoh (now polls).

  Not verified in sim:
  - overtaking and following between moving AGVs (the 2D sim AGVs do not see each other in their scans; covered by unit tests) — P3.7 scenario tests;
  - person side for passing is TODO(hardware) (any person blocks).
- [x] P3.2 agv_route — **DONE (sim) – needs hardware test**. New pure-Python package robot/agv_route, run in-process by agv_agent at 20 Hz from the AGV's stored graph and programs. Contents:
  - **planner:** joins the graph on a lane or near a node, never backwards in a one-way lane, skips blocked lanes.
  - **path:** dense lane paths, progress, stop-line cut, passing offsets.
  - **traffic port:** `TrafficPort`; LockedTraffic = default peer mode until agv_traffic runs (no zone is ever granted, so safety rule 7 holds); SoloTraffic for a single-AGV site/sim.
  - **behaviour tree:** Sequence/Fallback plus FollowRoute, GoToStation, Dock, ChargeUntil, AcquireZone, ReleaseZone, FollowPeer, Overtake, Reroute, PlanRoute, Wait*, SetLoaded; AlignOnMarker is a P3.4 placeholder.
  - **MissionRunner:** steps, loop, charge_below_pct detour, pause/resume/cancel, MissionProgress.

  FollowRoute does the following:
  - sends Nav2 `follow_path` (controller only, stays on the lanes) up to the next zone that is not held;
  - stops 0.5 m before it (stop line) and requests the zone chain within 3 m;
  - extends the path once granted, and releases zones the footprint has left;
  - applies lane speed, lowered by the leader limit / dock speed and an approach profile v <= sqrt(2·0.25·d) before every path end;
  - drives to a node heading only where the node has one (otherwise a position-only goal checker, so the swerve AGV does no needless turn);
  - on a navigation failure or a stopped leader, Reroute avoids the lane and re-plans.

  Agent changes:
  - start_mission runs stored programs (checked against the active graph); goto_node now also follows lanes and zone locks; goto_pose stays a free Nav2 goal.
  - Pause, soft E-stop, hardware stop or fault halt the run; only an operator resume continues it, and the step starts over.
  - Zones are released once left, also when idle.
  - A graph activated during a run is staged until the run is no longer active.
  - The CHARGING state; mission progress in AgvStatus.mission; the route path on `path`.
  - MISSION-SIGNAL-TIMEOUT / TRAFFIC-BLOCKED alarms; run events as `mission` events (audited).
  - New agent params `traffic_mode` (peer | solo), `follow_*_id`; launch arg traffic_mode; sim_serve.sh: TRAFFIC_MODE (solo for 1 AGV, peer for N > 1); nav2.yaml: `position_goal_checker`.

  Tests: agv_route 20, agent 37 (5 new mission tests), container 154 / 0 failures.

  Simulated check (`scripts/mission_backend_e2e.py`, REST only, sim-serve -Count 2 + test backend):
  - map, route graph and mission published;
  - AGV-02 goto_node through lock zone X stopped 0.02 m before the stop line and stayed;
  - AGV-01 ran the 2-loop shuttle A <-> K (loaded flag, wait, progress) in 138 s, ending 0.09 m from A, through a waypoint without stopping at up to 0.5 m/s;
  - pause held position (0.000 m in 4 s) until resume;
  - 91 audit entries.

  Found while testing:
  - a stale navigation status in the tick that sends a new path caused false failures (ignored now);
  - MPPI (7–10 Hz in the container) ran 1.6 m past a node at full speed, so the approach speed profile was added (also keeps it from rolling past a stop line);
  - a 180° in-place turn to the lane direction at the goal made Nav2's progress checker abort, so node headings are driven only when the node has one.

  Open:
  - peer zone locks / following / overtaking decisions (P3.3);
  - dock marker alignment (P3.4);
  - MPPI ramps up slowly on short paths in the container (measure/tune on the Pi 5).
- [x] P3.1 Route graph editor (sim). UI Map Studio gets a "Route editor" mode: map/graphEdit.ts (pure, tested: add/move/rename/delete nodes of type waypoint/station/charger/dock with 0.05 m snap, lanes with width, one/two-way, passing, speed limit, lock zone, reverse, local checks, lane hit-testing, undo/redo history of 100), map/useRouteEditor.ts (load latest or any version, new graph, debounced server validation against the map, save as the next version with base_version / 409 conflict, publish a saved version to chosen AGVs as their active graph, Delete / Esc / Ctrl+Z / Ctrl+Y), FleetMap editor hooks (drag nodes, click to add/select, chained lane drawing with a rubber band, selection highlight, heading ticks), screens/RouteEditorPanel.tsx (tools, node/lane properties, validation list, save, publish with per-AGV results, version list). Backend and AGV side already existed (validate/save/versions/publish endpoints; agent ConfigStore stores checksummed versions and the active graph). Tests: UI 63 (8 new for graph editing). Live check (2 sim AGVs, test backend + UI): 4 nodes + 3 lanes drawn by clicking, server warning "intersection N2 has no lock zone" cleared by setting lock zone X1 on the lanes, saved as v1, published to AGV-01/02: both report "v1 stored", serve_data/agv_0i/config/route_graph/hall.msgpack holds v1 (checksum, lock zones) and active.json names it. Not checked: driving along the graph (route following is P3.2); the sim container was stopped from outside right after the publish.
- [x] P2.3 UI camera panel + Phase 2 acceptance (sim). Backend: POST /api/v1/agvs/{id}/video (start/keepalive/stop relayed as VideoRequest, WHEP URL in the reply, start/stop audited, keepalives not; 404 unknown AGV, 504 no reply); detections already flow over /ws/telemetry (subscription detections:<id>). UI: telemetry store keeps the latest detections per AGV camera; CameraPanel in the Fleet context panel (camera buttons from AgvInfo.cameras, WHEP WebRTC player lib/whep.ts with retry while the AGV's encoder starts, canvas overlay lib/overlay.ts, keepalive every 5 s, stop on close/AGV switch); Tauri CSP allows http://*:8889. Tests: server 42 (video endpoint vs fake_agv), UI 55 (WHEP offer/answer/delete, refusal, retry; overlay geometry; detections reducer; panel states). Live check (2D sim AGV with synthetic cameras, test backend + UI): video 1280x720 playing with 'person' / 'truck' boxes on the objects; closing the panel stops the AGV stream within 3 s; start/stop in the audit log. Found while testing: WHEP POST right after start got 404 (encoder not publishing yet) -> retry. Phase 2 acceptance in sim: 3 AGVs live on one map (P2.1), video with detections (P2.2/P2.3), alarms raised and acknowledged (P1.6/P2.4).
- [x] P2.2 agv_vision — **DONE (sim) – needs hardware test**. robot/agv_vision: sources (V4L2 MJPEG / GStreamer via OpenCV, synthetic scene for sim), yolo.py (letterbox, YOLOv8/YOLO11 decode, class-wise NMS, Hailo on-chip-NMS format; numpy, tested), detectors (Hailo-8 via HailoRT API - untested without the HAT, CPU fallback via OpenCV DNN ONNX, mock, none; make_detector explains fallbacks), stream.py (ffmpeg libx264 ultrafast/zerolatency -> RTSP into MediaMTX, self-stop after 20 s idle), node (thread per camera, Detection2DArray per camera at infer_hz, camera_<name>/stream service, vision/health), MediaMTX config (WHEP :8889, UDP :8189) + vision.launch.py; included by agv_bringup (mock cameras in sim/gazebo). Agent: VideoRequest start/keepalive/stop -> vision stream service, WHEP URL, auto-stop 15 s after the last keepalive; detections forwarded to the fleet API (detections/<camera>, <= 5 Hz); CAMERA-FAIL / HAILO-FAIL alarms (cameras never stop the robot); AgvInfo.cameras. Images: python3-opencv, ffmpeg, MediaMTX 1.9.3 (pinned release binary) in dev + Pi images; Pi compose passes /dev/video0, /dev/video2, /dev/hailo0. Tests: vision 8, agent 32 (incl. video + detections over Zenoh), container 129; robot.ps1 sim-agent adds a video step (stream absent before the request, H.264 published while requested, stopped by itself after the keepalive timeout; detections person+truck arrive); WebRTC playback verified in the browser from Windows through Docker (MediaMTX player, 1280x720 live). Models are not included (see blockers).
- [x] P2.1 Multi-AGV networking — **DONE (sim) – needs hardware test**. rmw_zenoh peer-to-peer with no router: agv_bringup/config/rmw_zenoh_peer.json5 (derived from the rmw_zenoh 0.2.13 default: no connect endpoints, listen tcp/[::]:0, multicast scouting on) via ZENOH_SESSION_CONFIG_URI + ZENOH_ROUTER_CHECK_ATTEMPTS=-1 in the Pi image, dev compose and all sim scripts (zenohd removed); verified between two containers on one network with no router. Multi-AGV sim: sim_serve.sh AGV_COUNT=N / robot.ps1 sim-serve -Count N / start.bat docker N (1-5); each AGV /agv_0i, own data dir and fleet API port 7447+i, all localized on one shared map of the hall (world2d.rasterize + seed_sim, start poses (3,3),(3,5),(3,7)); sim_scan start_pose parameter. Fleet API discovery: backend multicast scouting on site or zenoh_connect list (docs/architecture.md section 8). Wired/Wi-Fi: agv_agent/link.py (active link = lowest-metric default route on an up interface, IP, Wi-Fi RSSI), failover event, NETWORK-WEAK below -75 dBm; actual failover by NetworkManager route metrics (deploy/pi/network). Nav2 tuning: MPPI 1000 x 50 (was 2000 x 56), bt_navigator server timeout 200 ms (20 ms timed out under load). Results: 3 AGVs online on one map in the backend, two driven at once (0.11 m / 0.02 m; the third stayed parked), link reported per AGV; agent 29 tests, container 118 tests. Limits: the 2D sim AGVs do not see each other in their scans; 3 stacks in one Docker VM run MPPI at 7-10 Hz (slow but they arrive).
- [x] Phase 1 acceptance (sim) — Gazebo Harmonic: sim/gazebo (agv_gazebo: swerve model with steering/wheel joints, casters, GPU LiDAR; hall world generated from the 2D world YAML; ros_gz bridge; gazebo.launch.py). Base driver hardware:=gazebo (simulated Mega safety chain, joint commands only with the contactor closed, sim clock). Results: robot.ps1 sim-agent -Gazebo all steps passed (SLAM goal 0.09 m, teleop + dead-man, map 15 x 19 m, AMCL goal 0.07 m, STOP ALL latch/release, max 0.50 m/s); Windows backend REST flow passed (0.08 / 0.06 m); wheel odometry vs ground truth ~4 cm after ~8 m; RTF 1.0 headless. Not simulated: sonars, IMU (gyro from odometry), cameras, battery. Container 115 tests, Windows robot 111 tests.
- [x] P2.4 Diagnostics v1 (sim): fleet_api.faults library (30 codes: severity, category, cause, fix steps, Arduino bits; test cross-checks the firmware enum); fake_agv on the library (Arduino fault_bits meaning; LiDAR loss stops motion and recovers without latching); server /faults, /agvs/{id}/diagnostics, /logs/{id}, /logs/{id}/export (audited), alarm fixes filled from the library; UI Diagnostics screen (health + self-test, faults with fix steps, logs with search/export, events, fault library). Live-tested every tab against fake AGVs. Tests: fleet_api 55, fake_agv 29, server 41, UI 45 (repo total 223).

## UI Transformation
Front-end only redesign of ui/ ("Precision Mission Control"). No backend, fleet API, robot or safety-logic changes.
Commits: `UI.<n>: <summary>`. Resume at the first unchecked task. Live checks: `.claude/launch.json` entries
`fake-agv-10` (10 AGVs with scheduled E-stop / bumper / comm drop / motor fault / low battery), `fcs-backend-live`
(isolated DB in .run/ui-live-data, test admin from ui/e2e/live.fixture.json), then `ui/e2e/seed_live.py`, then `fcs-ui`.

- [x] UI.0 Baseline + tooling: live-test harness (isolated backend, seed), dependencies (motion, three/R3F/drei/postprocessing, uPlot, fonts, Playwright), task list
- [x] UI.1 Design system: tokens (CSS variables + Tailwind theme, dark hero + light), local OFL fonts (Inter, JetBrains Mono), branding.ts, restyled primitives in src/design-system (button, panel, chip, input, select, tabs, switch, slider, dialog, skeleton, rings, gauges, sparkline, ticker, KPI tile, illustrations), app-wide prefs store (theme, accent, motion, quality, sound)
- [x] UI.2 App shell: frameless window + custom title bar (Mica via window-vibrancy, fallback), collapsible icon rail with animated indicator, command bar (Ctrl+K palette, alarm bell, user menu, STOP ALL always on top), route transitions, safety banners (E-stop latched, critical alarm until acknowledged), stacked toasts
- [x] UI.3 Sound: original Web Audio synth palette, categories + volumes, alarm repeat until ack, E-stop tone, admin-only lock for alarm volume, debounce/caps
- [x] UI.4 Boot + login: splash with real startup checklist (services, fleet network, AGV discovery, maps), skip, cold start only; glass login over ambient background
- [x] UI.5 Fleet Overview: KPI strip, AGV cards (battery ring, signal bars, mission progress, filter/search, reorder animation), context panel (speed gauge, quick actions, mini camera), alarms/events drawer
- [x] UI.6 3D digital twin: procedural AGV model (live steering/wheels), fleet scene (occupancy floor, lanes with chevrons, pads, lock zones, interpolated AGVs, path ribbons, labels, LiDAR), 2D/3D toggle, fly-to/follow/reset, quality presets with GPU auto-detect, WebGL fallback
- [x] UI.7 AGV Detail screen: hero 3D, tabs Overview / Cameras / Telemetry (uPlot live charts) / Parameters / Diagnostics / Logs
- [x] UI.8 Manual Drive cockpit HUD
- [x] UI.9 Map Studio editor feel (floating tool palette, validation cards, publish progress)
- [x] UI.10 Missions visual step timeline (drag and drop, icons, live progress)
- [x] UI.11 Tuning wizard (step bar, 3D part highlight, large plots, versions)
- [x] UI.12 Diagnostics (health gauge, component list, 3D fault hotspots, fault cards, animated self-test, logs)
- [x] UI.13 Settings sections incl. Appearance & Branding, Sound, Quality (live previews) + Replay restyle
- [x] UI.14 Design-system showcase page (dev only, both themes)
- [x] UI.15 Playwright: visual screenshots per screen x theme, STOP ALL from every screen
- [x] UI.16 Verification: every screen against fake_agv (faults, E-stop, critical alarm, offline/online, overtaking), dark/light, Performance + reduced motion; fps + cold start numbers; tests/lint/typecheck; .msi build
  - **Live run-through** (`ui/e2e/live-check.mjs`, fake_agv x10 restarted, live backend): critical alarm banner (ESTOP-A, repeats until acknowledged), E-stop banner + red chip/glow on AGV-03 at +21 s, AGV-07 offline at +32 s and back online at +62 s, bumper fault on AGV-05, motor fault on AGV-09, AGVs sharing passing lanes (R08, R09: overtaking corridor) all seen in the UI. Every screen opened against the live fleet in dark and light, 3D in Performance + reduced motion.
  - **Playwright** (`npm run e2e`, mocked backend): 20 visual baselines (9 screens + login x 2 themes) and 12 STOP ALL tests (every screen, with a confirmation dialog open, with the command palette open, from the palette; banners visible). Found and fixed: `#root` had its own stacking context, so a Radix dialog covered STOP ALL.
  - **Frame rate**, Fleet view with 10 live AGVs at 10 Hz, 1600x960, Intel integrated graphics (ANGLE D3D11, detected preset Balanced), headless Chromium without vsync, 8 s each (`ui/e2e/perf-measure.mjs`): 2D 181 fps; 3D High 42 fps; **3D Balanced 65 fps**; 3D Performance + reduced motion 88 fps. In the in-app browser (vsync) Balanced measured 57 fps. Fix found on the way: drei `<Environment>` cost ~10 fps on the iGPU; replaced by a one-time PMREM RoomEnvironment (StaticEnvironment).
  - **Cold start** (dev server, signed in, splash skipped) to the Fleet screen interactive: 1341 / 1436 / 1611 ms. Boot splash with the real checks (backend, fleet network, discovery, maps) to the shell: 2.9 s. three.js is a lazy chunk (908 kB), the start bundle 408 kB.
  - Unit tests 116 passed; tsc + ESLint clean (`scripts/test.ps1 -Only ui`: all checks passed). `deploy/windows/build.ps1`: `Fleet Control Station_0.1.0_x64_en-US.msi` (58 MB) built with the backend service.
  - Not checked: the frameless window + Mica backdrop in the installed desktop app (no screen access in this session; the code path compiles and falls back to "none" off Windows 11).
- [x] UI.17 Docs: operator manual screenshots + Appearance / Sound / Quality settings; final summary here
  - docs/operator_manual.md: start-up screen, sign-in, the new screen (title bar, command bar with Ctrl+K, banners, rail), Fleet screen with KPIs, 2D/3D and AGV detail, Missions timeline, the cockpit, and a new section 10 Appearance / Sound / Quality; 12 screenshots in docs/images/ui/ taken from the live app. docs/engineer_guide.md: appendix on the route editor, Diagnostics health and the calibration wizards. ui/README.md and CLAUDE.md (e2e, design system, live checks).

- [x] UI.18 Matte refinement (user review): matte black dark theme with neutral graphite surfaces, paper-white light
  theme, all gradients / glows / coloured borders removed (buttons, cards, chips, tabs, switch, slider, KPI tiles,
  gauges, rail, toasts, drawer, splash, login), monochrome primary buttons and placeholder mark, neutral disabled
  buttons, tighter radii, Geist / Geist Mono fonts; light-mode legibility (3D lanes no longer additive on the light
  floor, no bloom in light, theme-aware 2D labels / paths / lanes / walls, 3D zone labels); Showcase rebuilt (stacked
  theme sections, token backgrounds, 2-column grid); formatting fixes (rail "Maps" label, card titles in sentence
  case, selection styles); review capture spec; Playwright route-graph fixture fixed (`from` alias). Unit 116,
  Playwright 32, lint and typecheck clean; baselines and docs screenshots refreshed.

- [x] UI.19 Buttons, sidebar, card layout (user review): one button language - a single monochrome primary per view,
  neutral secondary buttons (hairline border, 1 px shadow), tinted status actions (pause / resume / soft E-stop: tone
  text on a faint tone fill), solid red only for hard safety actions (cockpit E-STOP, dangerous confirmations, STOP
  ALL); consistent icon sizes; `ActionRow` list for secondary card actions. Sidebar rebuilt: grouped sections (Operate,
  Plan, Maintain, System), icon + label rows (expanded by default, prefs v2 migration), icon-only rail with tooltips
  when collapsed, quiet filled active pill. Fleet side panel: primary actions first (Pause / E-stop, Manual drive), then
  speed and facts, then a "More actions" list; AGV Detail hero leads with the primary action. Cards: 20 px padding.
  Unit 116, Playwright 32, lint and typecheck clean; baselines refreshed.

- [x] UI.20 Factory floor view + tactile buttons (user review): new "Factory" floor style (default; toggle in the 2D
  toolbar, the 3D toolbar and the cockpit; Map Studio keeps the schematic map): polished concrete with 5 m joints,
  painted lane markings (yellow edges, white arrows / centre dashes, station / charger / dock boxes), pallet racking
  with cartons, building walls with kick band, steel columns with yellow guards - built from the floor map (occupied
  blocks at the edge = walls, inside = racks) or, with no map, a synthetic hall around the route graph and AGVs with
  rack rows kept clear of every lane (`three/factory.ts`, tested; notice shown). Instanced meshes (a few draw calls).
  Buttons rebuilt as tactile surfaces (`btn-*` utilities: inner top highlight, hairline border, soft shadow, pressed
  state; tinted status buttons with a faint inner ring; 10 px radius) and applied to the top-bar icons, alarm bell,
  search field, tab pills and STOP ALL; cockpit gamepad status icon-only. Unit 119, Playwright 32, lint and typecheck
  clean; baselines refreshed.

- [x] UI.21 Synthetic plant (user review): loading docks, glass office, green walkway with zebra crossings, column
  grid, production cells (CNC, assembly, fenced robot, conveyor) on epoxy inside the AGV loop, storage (racking runs
  along the walls, rack modules, floor pallet bays) outside it; same layout in 2D and 3D; lock zones as floor areas in
  factory mode; 3D camera frames the whole hall.
- [x] UI.22 Laptop screens (user review): layout checked at 1366x768 and 1280x720 (`FCS_REVIEW_SIZE=WxH` review
  captures). Sidebar becomes the icon rail below 1536 px (session-only expand), narrower side columns in Fleet / Map
  Studio / Missions / Tuning / Diagnostics / Settings, KPI strip in one row from 1024 px with compact tiles, alarm
  drawer ~16 % of the height, map / 3D toolbars icon-only in narrow panels (container queries), compact cockpit HUD
  (smaller sticks, gauge, radar, mini-map without names, icon-only switches, no help texts), no wrapping tabs or Map
  Studio header, shorter AGV Detail hero. New `e2e/laptop.spec.ts` (no horizontal overflow, STOP ALL fully visible,
  icon rail at 1280x720). Unit 119, Playwright 41, lint and typecheck clean; baselines refreshed; operator manual
  (Factory view, smaller screens).

- [x] UI.23 Buttons (user review): one machined material for every button - matte surface with a faint top-lit sheen,
  hairline ring inside the box, 1 px top highlight, contact + ambient shadow, half-pixel press; status actions
  (Pause / Resume / soft E-stop) are graphite buttons with a coloured icon instead of tinted fills (E-stop keeps red
  text); STOP ALL and the hard-safety buttons are a deep top-lit signal red with a dark rim, uppercase tracked label;
  radius 9 px. Unit 119, Playwright 41, lint and typecheck clean; baselines refreshed.

- [x] UI.24 UI audit (all screens, both themes): disabled buttons are flat (no sheen band, neutral icon); new `toggle`
  button variant for layers / views / presets / wizard choices (sunk graphite when pressed, never a white slab next to
  the primary action); styled selects (quiet chevron); solid E-stop banner (no washed-out brick in light theme);
  Replay draws the route graph (and builds the factory floor around it), no duplicate heading, time label never
  wraps; the synthetic plant is only generated around a route graph or map; cockpit hides the heading tape until an
  AGV is chosen and separates the Factory toggle; Settings content aligned with its nav. Unit 119, Playwright 41.

- [x] UI.25 Search palette opens below the command bar on laptop heights; dialogs centred under the bar. UI.26 Boot
  splash covers the command bar and carries its own STOP ALL at the same spot.
- [x] UI.27 2D map redesign (user review): calm control-room palette (neutral floor and structures, muted safety
  paint, soft shadows), lane travel bands flattened through an alpha filter (no dark joints), hairline centre lines,
  chevrons along one-way lanes, rounded-square station markers per type, waypoints only when zoomed in; AGVs as
  status dots with a white rim, heading beam, chevron and contact shadow (real footprint when zoomed in); names in
  pills with a status dot, placed without overlap (selected first). Unit 119, Playwright 43.

- [x] UI.28 Startup window and sign-in (user review): the desktop window starts hidden, is sized to the monitor's work
  area (1600x960 centred when it fits with margin, else maximized; was 1600x960 always, hanging over a 1280x800 @150 %
  screen) and is shown once the first frame has painted (`app_ready`, 4 s fallback). Splash: AGV illustration scaled
  to the screen and no longer clipped by its box, one fine progress line with the current step (checklist kept for
  screen readers), vignette instead of particles, site and skip hint in the footer. Sign-in: split layout with a dark
  brand panel (fleet plan with AGVs travelling the loop, three facts) and a left-aligned form (Caps Lock hint, inline
  validation, single focus ring on fields). Desktop window checked by the user on the 1280x800 @150 % laptop (2026-12-02).

- [x] FIX.1 Manual control could not be taken again (user report): when the app closed, reloaded or crashed while
  driving, the AGV stayed in MANUAL locked to the dead session and every new Take control got 409, even for the same
  user. Backend now tracks open drive sockets per control lock: a lock in use (socket open, or another user's lock
  idle < `control_idle_release_s` = 10 s) is still refused (rule 5); a dead session on the AGV (own, abandoned or
  unknown after a backend restart) is released first (audit `control_takeover`); a lock left without a drive socket
  for 10 s is released by the backend (audit `control_auto_release`) so the AGV returns to IDLE. Tests:
  test_control_locks, test_control_integration (server 64 passed); checked live against fake_agv with the on-screen
  stick (re-take after an unclean exit, AGV drove at the 0.15 m/s preset, auto-release back to IDLE).

- [x] FIX.2 Manual drive after an E-stop release (user report: AGV did not move, pill said "Dead-man released"):
  releasing the E-stop leaves motion disabled by design (never auto-resumes), so the AGV ignored the stick, and
  Manual Drive did not say why. The cockpit now shows "Motion disabled: enable motion to drive" in the dead-man
  pill and an "Enable motion" button (deliberate, audited `enable_motion`) while the AGV is online with motion off
  and no E-stop/fault. No backend or AGV behaviour changed. Unit 120, Playwright 43; checked live against fake_agv
  (E-stop, release, take control, stick ignored, Enable motion, stick drives).
- [x] FIX.3 First CI run on GitHub failed (Python jobs, `server` step). Reproduced with the tests pinned to 2 CPU cores.
  - Backend: Take control judged the holder from the last cached 10 Hz status, so for about 100 ms after a take it
    skipped its own lock check. The AGV still refused the second driver (rule 5 held), with a generic message. A
    status older than the lock (AGV clock, at most `STATUS_CONFIRM_S` = 2 s) no longer overrides the lock.
  - Tests: the comm drop in test_integration is triggered by the test, not by a timer; diagnostics waits for the
    alarm itself; the control test waits for the status.
  - CI: wrong `cd` before the agv_gazebo checks; the Python job uses bash on Windows too (PowerShell hid failures
    of all but the last command in a step).
- [x] TB.1 Test bot — **DONE (sim) – needs hardware test**. User request: try manual driving on a real small robot
  (4-wheel skid-steer soccer bot: Pi, Mega, USB webcam, 2 x IBT-2, 12 V geared motors, no encoders, no other
  sensors) before the AGV exists. Guide: docs/testbot.md (wiring, flash, Pi setup, first drive, calibration).
  - Firmware `env:testbot` (src/testbot/main.cpp, include/pins_testbot.h, 115200 baud): protocol message 0x0A
    WHEEL_DUTY (signed permille per side); lib/fcs_logic/fcs_drive (DriveGate: zero unless the safety monitor
    allows motion, 200 ms command timeout, clamp, slew limit with immediate braking; bridge_pwm); IBT-2 EN pins =
    contactor; SafetyInputs.battery_fitted (no BATTERY-MON without a monitor); optional NC E-stop on D2. Native
    tests 48 (+5), golden WHEEL_DUTY frame on both sides; testbot build RAM 17.5 %, mega build unchanged.
  - Pi: protocol WheelDuty, ArduinoLink.set_wheel_duty (on change + 50 ms), MegaPwmBus (HubMotorBus, open loop:
    pwm_full_duty_rpm / pwm_max_duty / pwm_min_duty, feedback = expected speed), DriverCore drive_type=skid (vy
    dropped, steering 0, v = vx - wz*y, same limits/ramps/timeouts), node hardware=testbot,
    config/base_driver_testbot.yaml; agent lidar_fitted + capabilities params (no LIDAR-FAIL / LiDAR stop, health
    "not fitted"); agv.launch.py robot_type:=agv|testbot (no rplidar, vision cameras/devices/size args -> one
    640x480 webcam, detector none, odom_only, solo, auto_charge off); Pi entrypoint/compose ROBOT_TYPE, setup.sh
    --robot-type, udev rules for 2341:0010 and CH340 Megas.
  - Tests: base driver 77, agent 66 on Windows; container colcon 228 (0 failures); `robot.ps1 sim-testbot`
    (robot/docker/testbot_check.sh): boot IDLE without LiDAR, skid param, enable, forward 0.2 m/s with no crab,
    steering 0, spin sides opposite, dead-man stop: all pass.
  - Not verified: real IBT-2/motors/PWM, the CH340 udev match, webcam formats, `setup.sh --robot-type testbot` on a
    Pi, open-loop speed calibration.
- [x] TB.3 Mega link never left HELLO on the real test bot (found on the user's Pi over SSH): opening the USB port
  resets a genuine Mega 2560, and its stk500v2 bootloader keeps waiting while bytes arrive, so HELLOs every 200 ms
  held it in the bootloader for ever (0 bytes received; a probe that waited 2.5 s got HELLO_ACK). ArduinoLink
  `boot_delay_s` (quiet after open and after every link restart), base driver param `mega_boot_delay_s` 2.5 s for
  serial hardware (real, testbot; 0 for mocks). Affects the real AGV too. Base driver tests 79. Verified on the
  user's Pi: hello -> testbot firmware -> config -> contactor open in 2.5 s.
- [~] TB.4 Test bot LiDAR (RPLIDAR A2M12) — **software DONE (sim); LiDAR working since TB.5, driven map pending**.
  - Found on the bot: starting the LiDAR motor trips the Pi's USB current limit (kernel "over-current change"); Mega
    and webcam drop off USB too (base driver restarts by itself, motion stays blocked). The Pi runs from a phone
    charger that announces 900 mA, so USB is limited to 600 mA. Needs a 5 A supply or a powered hub.
  - The LiDAR has not given a scan yet: no answer at 256000 baud; one valid reply at 115200 right after a USB reset.
    Retest after the power fix, then check the LiDAR-adapter cable.
  - Fixed (affects the real AGV too): agv.launch.py started `rplidar_node`, which ros-jazzy-rplidar-ros 2.1.0 does not
    have; the executable is `rplidar_composition`. `track_m` in the per-robot base_driver.yaml was always
    overridden by the launch default; now only an explicit launch argument or the tuned value overrides it.
  - New: launch `lidar`, `lidar_baud`; navigation `nav2:=false`; agent `autonomy` (false on the test bot: goals and
    missions refused, SLAM + localization allowed); setup.sh `--lidar`, `--lidar-baud`; .env LIDAR, LIDAR_BAUD.
  - Tests: container 231 (0 failures), `robot.ps1 sim-testbot` now also checks SLAM with a simulated LiDAR (3 of 3
    runs pass). The old check was flaky (2 of 3 runs failed on the previous commit too): it now retries with a limit.
  - Installed on the bot with `--lidar false`: IDLE, Mega link ready, webcam 8 fps. Rollback: image
    `fcs/agv-pi:before-lidar` and `~/fcs-rollback` on the Pi.
- [x] TB.5 LiDAR running on the test bot.
  - No data: the speed switch on the LiDAR's USB adapter was at 115200; the A2M12 needs 256000 (replug after changing).
    Power: 5 V from a bench supply on the adapter's 5 V port; no USB over-current any more.
  - Driver crash (affects the real AGV too): apt rplidar_ros 2.1.0 writes past its buffer with angle_compensate in
    Sensitivity mode (`malloc(): invalid size`, every start). pi.Dockerfile now builds Slamtec's 2.1.4, pinned by commit,
    and the build checks that it is the one used. The dev image keeps the apt version (no LiDAR hardware there).
  - Measured on the bot: 10.2 Hz, 1800 points, health OK, state IDLE, LiDAR check ok; SLAM started from the PC and built
    a 128 x 75 cell map standing still (not saved). No returns at -80..-40 and +40..+100 deg: check for obstruction.
  - Installed with `--lidar true`. Rollback: image `fcs/agv-pi:before-tb5`, `~/fcs-rollback/tb5`.
  - Measured by the user (2026-12-19), entered on the Pi: track 0.255 m, wheel 0.070 m (base_driver.yaml); LiDAR
    x 0.11, y 0, z 0.18 m as launch arguments in /var/lib/fcs/config/launch_args (survives a reinstall). Yaw: default pi confirmed with the cable to the back.
  - The Pi's SD card (no-name, reports "SD16G" for 58.6 GB, manufacturer ID 0) hung once, power cycle needed: replace it.

- [x] TB.6 Recovery from USB drops (seen on the bot: LiDAR and webcam left USB together for 0.5 s, cause unknown, the
  LiDAR returned as ttyUSB1 and stayed silent).
  - pi.compose.yaml mounts the live /dev with device_cgroup_rules (ttyACM, ttyUSB, video) instead of a fixed device
    list; also fits the real AGV. Only the Hailo-8 stays under `devices:`; setup.sh comments that line out if not fitted.
  - agv_bringup lidar_guard: no scan for 3 s -> ends the driver (it hangs on a dead port), launch respawns it.
  - Per-robot launch arguments in /var/lib/fcs/config/launch_args.
  - Tested on the bot by de/re-authorizing USB: LiDAR + webcam (LiDAR as another ttyUSB) back after 9.5 s, Mega
    after about 5 s, webcam 8 fps. During a LiDAR loss the bot is in FAULT, manual control is dropped and must be taken
    again. Rollback: image `fcs/agv-pi:before-tb6`, `~/fcs-rollback/tb6`.
- [x] TB.7 Live mapping view and suggested routes — **DONE (sim); installed on the bot, live map arrives every 2 s while standing still (13 in 40 s, 3 KB, CPU 18 %); driven map pending**. Rollback: image `fcs/agv-pi:before-tb7`.
  - While mapping the agent publishes `live_map` on every SLAM update; `AgvStatus.mapping`; `GET /agvs/{id}/live-map`.
  - 2D, 3D, Map Studio and chase view show the measured walls and floor, and the driven path. With a real AGV the synthetic
    hall is never shown. Leaving Map Studio no longer loses "Stop and save map".
  - Route editor "Suggest routes": centre lines of the free floor with clearance max(0.30 m, width/2 + 0.10 m), unexplored
    space blocked, one undoable unsaved edit. Repeated route warnings are grouped.
  - Checked in the app with the real robot stack (test bot profile, slam_toolbox, simulated LiDAR): drive, save, suggest,
    save routes. Container tests 238, sim-testbot, fleet_api 65, server 66, fake_agv 30, UI, scenarios 21, e2e 43.
- [x] TB.8 Self-driving and auto mapping for the test bot — **DONE (sim) – needs hardware test**. Off by default;
  per robot `autonomy:=true body_length_m:= body_width_m:=` in launch_args (docs/testbot.md section 9, attended only).
  - Movement from LiDAR scans (agv_navigation `scan_odometry`, numpy ICP): on for every test bot with a LiDAR, also while
    mapping by hand. No released Jazzy package does this without PCL/VTK (rf2o, laser_scan_matcher: source only).
  - `nav2_testbot.yaml` over `nav2.yaml`: differential drive, regulated pure pursuit, 0.15 m/s, LiDAR only.
  - Auto mapping: agent `frontier.py` + `explore.py`, `start_mapping {auto}`, `AgvStatus.auto_map(_note)`, heartbeat
    `apps`; "Auto map" in Map Studio with a safety confirmation.
  - Found on the way, also on the real AGV: since P3.2 every goto_pose failed, because nav2.yaml has two goal checkers
    and Nav2's stock behaviour tree names none. The launch file now names it; `sim-agent` passes again.
  - `sim-testbot-auto` (flat of 8 x 6 m, wheels reporting 30 % too much): ALL PASS. Auto map in 128 s,
    94 % of the flat, nearest gap 0.18 m, max 0.150 m/s, position error <= 0.03 m; point and route end within 0.08 m;
    closing the app, STOP and a wall (0.05 m to spare) stop it and it stays stopped. Parts: `drive`, `stops`.
  - Known, older: leaving the Fleet 3D view logs a React `removeChild` error from drei `<Html>` (FleetScene3D.tsx); the
    next screen works.
  - Installed on the bot 2026-12-20 (image 86a5d830553c, self-driving off; `start_mapping {auto}` refused). Standing still
    for 45 s: position within 0.008 m / 0.2 deg. CPU 17 %, but the Pi reached 81 C while mapping (no cooler): fit one before
    self-driving. Rollback: image `fcs/agv-pi:before-tb8`.
  - Open on the bot: wheel test on a box, hand-driven map, `pwm_full_duty_rpm` / `pwm_min_duty`, body size, CPU load.

### UI Transformation summary (2026-12-01)
**What changed.** The whole Tauri UI was rebuilt on a new design system (dark-first glass "Precision Mission
Control", polished light theme, white-label branding), a new shell (frameless window with Mica, custom title bar,
command bar with Ctrl+K palette, alarm bell, user menu, collapsible rail, route transitions), a cinematic boot
splash with real start-up checks, a glass sign-in, an original synthesized sound palette, and a procedural 3D digital
twin (fleet view, AGV Detail mirror, Diagnostics hotspots, Tuning illustration, cockpit chase view). Every screen was
redesigned: Fleet Overview (KPIs, cards, 2D/3D, context panel, drawer), a new AGV Detail screen, the Manual Drive
cockpit HUD, Map Studio editor, Missions timeline, Tuning wizard, Diagnostics, Settings (8 sections), plus a dev-only
showcase. No backend, fleet API, robot or safety-logic change (only the UI reducer learned the existing "sonar"
stream and ignores unknown streams).

**Design decisions.**
- One token source: CSS variables (switched by theme, accent written at runtime) consumed by Tailwind via
  `@theme inline` so themes nest (`.dark` cockpit inside the light theme, showcase columns); canvas/WebGL read the
  same values through `design-system/tokens.ts`. Status colours fixed (spec hexes for fills; lighter text variants
  in dark, darker in light, so text stays >= 4.5:1 on the glass).
- Glass in three elevations; 10/14/20 px radii mapped onto Tailwind's md/lg/xl so existing markup followed; text-xs
  raised to 13 px (minimum body size). Operator actions are >= 40 px; dense editor controls 36 px.
- STOP ALL in the command bar with the highest app z-index, no stacking context on #root (Radix portals below it),
  request sent before any feedback; palette and popovers in-tree. Critical alarm / E-stop as persistent banners;
  splash closes on a critical alarm; per-screen error boundary.
- Sound synthesized with Web Audio (no files, no licences); alarm category can only be lowered to 35 % and only by
  an admin (per device). Tauri's WebView gets `--autoplay-policy=no-user-gesture-required` so the start-up chime
  plays.
- 3D lazy-loaded; procedural AGV true to the 600 x 450 mm hardware; no downloaded models, HDRs or fonts (drei Text /
  Environment presets would fetch from a CDN). Quality presets with GPU detection; WebGL missing -> 2D only.
- Splash is SVG/CSS (no three.js at cold start) and waits only for real work plus a 2.4 s reveal minimum (0.25 s
  with reduced motion); skippable; `?splash=0` for tests.
- KPIs (uptime, missions today, battery time) are derived in the UI from telemetry and the event log (no contract
  change); see follow-ups.
- Visual tests run against a mocked backend (deterministic), canvases masked; live behaviour is covered by the live
  scripts against fake_agv.

**Performance** (Intel integrated graphics, 10 AGVs at 10 Hz, 1600x960): 2D fleet 181 fps; 3D Balanced 65 fps
(57 fps with vsync in the in-app browser), High 42 fps, Performance + reduced motion 88 fps; cold start to an
interactive Fleet screen 1.3-1.6 s; boot splash with real checks 2.9 s. Render budget test unchanged (<= 12 commits
per second of telemetry).

**Follow-ups** (not done, would need contracts or hardware):
- Server-side KPIs (fleet uptime per shift/day, missions completed) instead of UI-derived values; "missions today"
  counts "mission complete" state events, so looping demo missions show 0.
- Sonar mounting angles are not in the fleet API (blocker "sonar mounting angles"); the cockpit assumes 8 sonars every
  45 degrees like the simulator (`drive/Hud.tsx`, TODO(hardware)).
- Alarm-sound floor and admin lock are per PC (localStorage); a site-wide setting would need a backend setting.
- Lock-zone "held" tint is derived from AGVs' current lane; the real lock owner is not in the telemetry.
- Check the frameless window + Mica backdrop and the start-up chime in the installed desktop app on Windows 11.
- Code signing for the .msi (existing blocker).


## Next up
- [ ] Phase 0 acceptance: clean clone builds on Windows (done) and in the dev container (pending Docker); fake_agv runs 5 AGVs on Windows (done); CI green (pending remote)
- [ ] Phase 1 acceptance on a real AGV (needs M0601 protocol, pin map, measurements — see Blockers)
- [x] Phase 3 acceptance (sim): 8 h soak with 3 AGVs and no PC, all scenario tests pass (P3.7)
- [ ] Phase 4 acceptance: fresh PC and Pi set up from the docs alone (docs ready: engineer_guide.md, deploy/README.md, hardware_bringup.md; needs a real PC and Pi); all failure-injection tests pass in simulation (done, P4.1); pilot checklist ready (done, docs/pilot_test_plan.md)

## Decisions log
- 2026-12-01 (UI.18): after the user's review the chrome is matte and flat: no gradients, glows or coloured borders; colour is reserved for status (dot + icon + label) and safety (STOP ALL, banners). Primary buttons are monochrome; Geist replaces Inter. Additive glow is used in 3D only in the dark theme.
- 2026-12-01 (UI Transformation): see "UI Transformation summary" above: one CSS-variable token source with `@theme inline`; STOP ALL above every overlay with no stacking context on #root; synthesized Web Audio sounds with an admin-only alarm floor; lazy procedural 3D with quality presets and no CDN assets; UI-derived KPIs; Playwright visual tests on a mocked backend.
- 2026-11-30 (P4.4): Telemetry frames are batched in the UI (one store update per 50 ms) instead of changing the backend's per-AGV frames: the backend stays simple and every client is protected. Render budgets and axe checks are unit tests, so a regression fails CI. Status colours are theme variables: one set for fills and text per theme, at least 4.3:1.
- 2026-11-30 (P4.3): The backend ships as one PyInstaller folder (`fcs-backend` with run/backup/restore/service), the same on Windows and Linux. The MSI registers the service natively with WiX ServiceInstall (no NSSM/WinSW download). Installer-only Tauri settings live in tauri.installer.conf.json, so development builds need no backend build. Service data lives in %ProgramData%\FCS (Linux: /etc/fcs + /var/lib/fcs-server) and is kept on uninstall. The Pi gets Docker CE from Docker's apt repository (bookworm has no compose v2) and a hardware watchdog.
- 2026-11-30 (P4.2): One mechanism for logs, events and replay: an append-only journal on each AGV, read by the PC with a per-AGV cursor (`seq > cursor`) whenever the AGV is online. A PC outage is a cursor that is behind; there is no special reconnect path. Track points are recorded on the AGV (not from PC telemetry), so a replay window can include time when the PC was off. Live and uploaded events are de-duplicated by (AGV, stamp, kind, message).
- 2026-11-30 (P4.1): A lock zone is also occupied by any fresh AGV whose footprint touches it, held or not, and an AGV inside a lock zone has top lock priority. A Pi reboot does not resume a mission: the Mega latches HEARTBEAT-LOST, the agent boots into FAULT, and an operator clears, enables and restarts (rule 4 spirit). Manual control is bound to the PC backend instance that granted it (PcHeartbeat.instance_id) and ends 10 s after that instance goes silent; the 300 ms dead-man stays the stopping mechanism.
- 2026-11-30: Passing needs the lane wide enough for two footprints side by side (3.6 m with the 0.45 m radius); a leader is not shifted aside. Narrow two-way lanes need a lock zone (validation warns). Scenario tests run the real agent cores in one process (sim/scenarios) instead of Gazebo, so 8 simulated hours take ~4 minutes.
- 2026-11-24: PC side is Windows-native with NO ROS. Backend + Tauri app + fake_agv run natively on Windows; backend talks to AGVs only through the ROS-free fleet API over Zenoh (zenoh-python, MessagePack) defined in `fleet_api/`. ROS 2 Jazzy is used only under `robot/`, built/tested in a Docker dev container (or WSL2 Ubuntu 24.04), never on Windows directly. PC installer is a Windows .msi with the backend as a Windows service (Linux .deb secondary). — User develops on Windows; keeps the PC free of ROS and makes the PC a thin, replaceable client of the fleet.
- 2026-11-24: Zone locks are decentralised with acks + majority quorum (docs/traffic_protocol.md §2) — plain "nobody fresh holds it" is unsafe under network partitions; stale peers block instead of being ignored.
- 2026-11-24: Fleet API commands use one queryable per AGV (`fcs/agv/<id>/cmd`) with a command enum; config/logs/video are separate queryables. AGV id is an int 1–999, key segment zero-padded to 2 digits.
- 2026-11-24: Python packages use the src/ layout (`fleet_api/src/fleet_api`, `sim/fake_agv/src/fake_agv`) — with a flat layout the project folder `fleet_api/` shadowed the editable install as a namespace package whenever a command ran from the repo root (`ImportError ... unknown location`). Regression test: sim/fake_agv/tests/test_cli.py.
- 2026-11-24: ROS interface files are statically checked on Windows/CI by scripts/check_ros_interfaces.py so mistakes surface before the Docker build.
- 2026-11-24: Backend teleop runs over WebSocket `/ws/teleop/{id}`, not REST: 20 Hz input, control lock checked per message, velocities clamped to the manual limit on the PC too (rule 6, defence in depth); the AGV's 300 ms dead-man remains the safety mechanism.
- 2026-11-24: Backend writes telemetry-driven rows (alarms, events, AGV records) on one writer thread; audit rows for commands are written synchronously before the HTTP reply (rule 8).
- 2026-11-24: Firmware keeps every decision in portable lib/ code (native-tested); src/ is hardware glue. Native tests use WinLibs GCC on Windows (PlatformIO `native` needs a host compiler); clang-format comes from the PyPI wheel so Windows and CI use the same version.
- 2026-11-24: Firmware config keys that depend on hardware (steps/deg, steering limits, home offsets, sonar mounting angles) are *required*: until the Pi sends them after boot, CONFIG_INVALID keeps the contactor open and homing is refused, so placeholder defaults can never move the robot. Added keys 14–27 to docs/serial_protocol.md.
- 2026-11-24: Sonar stop semantics: translating -> sonars within ±60° (`sonar_cone_cdeg`) of travel; spinning in place -> all sonars; reading 0 = obstacle; no complete sweep for 1 s while moving -> SONAR_STOP. No heartbeat since boot opens the contactor without latching HEARTBEAT_LOST. Stepper drivers are disabled while an E-stop input is active.
- 2026-11-24: Homing uses an expanding zig-zag around the start angle (±10°, ±20° … ≤ `home_search_cdeg`) and references on the sensor edge approached in the negative direction — minimal travel because the steering range is limited by the hub-motor cable, and a repeatable reference.
- 2026-11-24: Maps travel as fleet_api MapDoc (8-bit grayscale PNG + ROS map_server metadata; free_thresh 0.196 so unknown cells are not free) and are stored in the PC database, one row per version. The PC owns version numbers for maps, route graphs and missions (latest + 1 on every save, checksum recomputed); AGVs keep the PC version and refuse older ones unless `force`.
- 2026-11-24: Route graphs and missions may be saved as invalid drafts (the reply carries the validation); publishing re-validates and refuses invalid documents. Graph nodes and pose goals must lie on free cells of the referenced map when the PC has it; otherwise goals are allowed with a warning (the AGV planner still checks).
- 2026-11-24: UI uses TypeScript 5.9, not 7 (typescript-eslint and openapi-typescript require < 6.1). Backend response types come from the OpenAPI schema dumped offline (`python -m fcs_server.openapi`); WebSocket messages and the registry view are typed by hand in ui/src/api/types.ts.
- 2026-11-24: UI telemetry: one WebSocket per session with reconnect; a pure reducer in a Zustand store; staleness from local receive time; the PixiJS map reads the stores on each frame (no React re-render per message). STOP ALL has no confirmation (stopping is the safe direction); release E-stop and other dangerous actions confirm. Esc = soft E-stop of the selected AGV (latching, needs an engineer to release) as specified.
- 2026-11-25: agv_agent keeps its logic ROS- and Zenoh-free (AgentCore behind a small RobotPort/RobotView boundary) with fake_agv's command semantics, so the backend/UI behave the same against the simulator and a real AGV; the agent owns the navigation mode and runs agv_navigation as a child process (SLAM <-> localization switches from the PC). SLAM maps are converted from the live OccupancyGrid (no map_saver files). ROS namespace is zero-padded /agv_07 (fleet API convention).
- 2026-11-25: Headless navigation tests use sim_scan (2D raycast of a wall-segment world driven by the mock base's exact odometry) instead of Gazebo: seconds to start, runs in the existing dev container, exercises the real SLAM/Nav2/collision-monitor configs. Gazebo stays for the Phase 1 acceptance and traffic tests. Global planner allows unknown space (goals behind unexplored areas while mapping); local costmap and collision monitor still stop for anything sensed.
- 2026-11-25: Pi runtime is one container (fcs/agv-pi) with host networking (rmw_zenoh peer discovery + fleet API), serial devices by udev symlink (/dev/agv_mega, /dev/agv_lidar, /dev/agv_rs485) and /var/lib/fcs mounted as /data for maps and per-robot config.
- 2026-11-25: agv_base_driver keeps all logic ROS-free (`BaseDriver.step()`), so it is tested on Windows with pytest; node.py is a thin rclpy wrapper tested in the container. Command timing uses the monotonic clock, not ROS time. Each wheel is capped at the speed limit (not only the body speed), and the acceleration ramp continues from the speed actually commanded after alignment scaling, so wheels never jump when steering catches up. The Mega steering range (`mega.steer_min/max_cdeg`) is the single source for the kinematics steering limits.
- 2026-11-24: Repository root is the working folder `D:\Control Software` (the `fleet-control/` of the master prompt) — so CLAUDE.md is picked up automatically by every session.

- 2026-11-26: agv_route runs in-process in agv_agent as a ROS-free library (not a separate ROS node with LoadMission/StartMission/GoToNode interfaces): the agent already owns state, commands, the config store and Nav2 access, so one process avoids a second state machine and keeps it testable on Windows. Lanes are driven with Nav2 FollowPath (controller only) instead of NavigateToPose so the AGV stays on the lanes and stops at zone stop lines. Traffic is behind TrafficPort; until agv_traffic exists the default grants no zone (rule 7).

- 2026-11-30: agv_traffic, like agv_route, runs in-process in agv_agent as a ROS-free library; only the message transport is ROS (/fleet/peers, /fleet/locks/*). Lock freshness uses local receive times (no cross-AGV clock comparison). A zone is an area: the union of its lanes' corridors (lane width); stop lines and releases are measured from the AGV footprint to that area. The site roster is a fleet_api document published by the PC and stored on every AGV; a launch parameter is only a fallback for simulation.

- 2026-11-30: Tunable parameters are versioned on the PC per AGV; the AGV stores only the active set and the launch file reads it at start, so restart-only values apply without the PC. Rollback publishes old values as a new version (AGV versions only increase). Wizards never write parameters themselves: they propose, the engineer saves a version. Wizard motion reuses manual control (control lock, teleop path, dead-man-like keepalive) instead of a new AGV state.

## Blockers / needs human
- Code-signing certificate for the Windows .msi (without it SmartScreen warns on every install). Who provides it, and the timestamp server.
- Vision models: choose the detection model and licence (spec says YOLOv8s/YOLO11s; Ultralytics weights are AGPL-3.0, which conflicts with a proprietary product), provide the Hailo-8 HEF (Hailo model zoo / Dataflow Compiler) and an ONNX for the CPU fallback in /data/models. HailoRT .deb + Python wheel must come from the Hailo developer zone (login). Camera udev names for the two C260.
- (resolved session 10) Docker Desktop runs; robot dev container verified.
- No git remote — CI (.github/workflows/ci.yml) has never run. User: create a GitHub repository and push (`git remote add origin <url>; git push -u origin main`) when ready.
- M0601 hub motor RS485 protocol document — needed for `M0601Bus` (team / motor vendor).
- Arduino wiring diagram / pin map — firmware/agv_mega/include/pins.h is a proposal. Also needed: how the E-stop state is sensed (aux contact/opto, polarity), bumper switch type (NO/NC), TB6600 ENA wiring, level interface for the 6–36 V inductive sensors, contactor MOSFET gate pull-down (must exist), WS2812B LED count, INA226 shunt value. (Electrical/hardware team.)
- Mechanical measurements: steps/deg (TB6600 microstep DIP setting), steering limits from the hub-motor cable, homing sensor offsets, sonar mounting angles, distance between the two hub modules (track). (Mechanical team; sent by the Pi as firmware config.)

- Dock design: the marker (currently assumed: a free-standing flat plate 0.40 m wide at LiDAR height, 0.7 m ahead of the docked base so the front sonar stays beyond the Mega's 250 mm stop distance and the collision-monitor stop zone), the charging contact geometry (floor spring contacts under the AGV?), the charger current and the charging-current threshold (0.5 A). (Mechanical / electrical team.)

## Hardware tests pending
- TB.4/TB.5 test bot LiDAR: the blind sectors, the mounting position and yaw, and a map of a room driven by hand.
- TB.1 test bot — wheels off the ground: directions per side (motor_invert), dead-man stop, STOP ALL, Mega USB pull,
  EN pull-downs keep the bridges off during flashing; on the floor: pwm_full_duty_rpm calibration, webcam video.

- P4.3 — install the .msi on a clean Windows PC (service FCSBackend running, UI connects, upgrade with a newer .msi keeps data, uninstall keeps %ProgramData%\FCS); restore a backup there; `setup.sh` on a fresh Pi 5 with the real image, HailoRT .debs and network profiles (reboot, stack comes up, watchdog active, time from the PC); AGV backup/restore on the Pi.

- P4.2 on the fleet — run missions with the PC off for an hour, start it: Replay shows the hour, the audit log holds the state changes, the upload does not disturb the missions; journal write rate and SD card usage on the Pi over a day; pull power during writing and check the journal resumes; Pi clock (NTP) offset vs the PC.

- P4.1 on the fleet — switch off the Wi-Fi AP (one AGV, then all) during mission loops: AGVs wait at zone entrances and recover; kill the backend during manual drive: AGV stops, control ends after 10 s, restarted backend takes control; reboot a Pi while its AGV stands in a lock zone: nobody enters, FAULT after boot, clear + enable + restart; pull the Mega USB while driving: stop, FAULT, no auto-resume; freeze one agent (`docker pause`): others wait 30 s, then continue away from it.

- P1.1 firmware bench test — flash `pio run -e mega -t upload`; with a USB-serial test script: HELLO/HELLO_ACK, all CONFIG keys (CONFIG_INVALID clears), heartbeat at 20 Hz then stop it -> contactor opens within 200 ms and lights go to fault; E-stop and each bumper open the contactor and latch until FAULT_CLEAR + MOTION_ENABLE; sonar ranges plausible for each of the 8 sensors and SONAR_STOP while "moving" toward an obstacle; homing of both modules from several start angles (ends straight ahead, never beyond the cable range); IMU and battery readings plausible; LED patterns and tower; `crc_errors` stays near 0 at 1 Mbaud with the LED strip animating; pull the USB cable / hang the loop -> MCU watchdog resets with the contactor open.

- P1.2 base driver on the AGV — set `use_mock_hardware:=false` (after M0601Bus exists) and measured `track_m`, `motor_invert`, `mega.*`; check HELLO/config/homing at 1 Mbaud on /dev/agv_mega; drive 1 m straight / crab / spin at 0.2 m/s and compare odometry with a tape measure; unplug teleop -> wheels stop within 300 ms; stop cmd_vel -> within 500 ms; E-stop and bumper -> enable dropped, no resume without clear + enable.

- P1.3 on the AGV — check udev IDs of the Mega, LiDAR and RS485 adapter; measure LiDAR/sonar/IMU/camera mounting and pass as launch args; MPPI loop rate on the Pi 5 (target 20 Hz; lower batch_size if not met); map the hall with slam_toolbox, then localize with AMCL from a station pose; collision monitor stops for a person stepping into the stop zone (LiDAR and sonar); sonar range layer marks glass/low obstacles the LiDAR misses.

- P1.4 on the AGV — boot without PC (stored map + last pose -> localized), PC reconnect shows logs/alarms, Map Studio SLAM on the real hall, MPPI overshoot on the Pi 5, STOP ALL over Wi-Fi.

- P2.1 on the fleet — multicast between AGVs on the site Wi-Fi (else fixed peers), cable pull on a moving AGV: failover event, no stop; NETWORK-WEAK at the edge of coverage; interface names on the Pi.

- P2.2 on the AGV — both C260 at 1280x720/15 fps through the USB hub, Hailo-8 inference rate and latency with the chosen HEF, CPU fallback rate on the Pi 5, libx264 CPU load while streaming, WebRTC over the site Wi-Fi.

- P3.4 at the dock — marker detection range and accuracy with the real plate, docking repeatability, contacts close at the docked pose, INA226 current sign / charging threshold, undock clear of the dock, auto-charge behaviour on the floor.

- P3.5 on the AGV — camera field of view and mounting (bearing accuracy), LiDAR/camera range agreement for a person at 2/5/10 m, slow and stop rules with a real person (and a forklift), hold time feel.

- P3.6 on the AGV — IMU bias on the real MPU (temperature drift), odometry distance with a tape over 5 m on the site floor, rotation scale, LiDAR mounting against a squared wall, steering home offset sign and range with a measured wheel, motor step response once M0601 gains exist, C260 intrinsics with a printed 9x6 board.

## How to run (keep current)
- One click: `start.bat` (fake AGVs + backend + desktop app), `start.bat browser`, `start.bat docker` (real robot stack in Docker, 2D sim), `start.bat gazebo` (real robot stack on a Gazebo-simulated AGV), `start.bat none`; `stop.bat` stops everything (scripts/start.ps1, scripts/stop.ps1). start.bat refuses to reuse a backend that runs for another simulator.
- Gazebo: `.\scripts\robot.ps1 sim-agent -Gazebo` (end-to-end check), `.\scripts\robot.ps1 sim-serve -Gazebo` (AGV for the Windows backend/UI); package sim/gazebo (agv_gazebo)
- Setup: `.\scripts\setup.ps1` (creates .venv; installs fleet_api, fake_agv, server, PlatformIO, clang-format)
- Sim: `.\scripts\sim.ps1` (= `python -m fake_agv --count 5 --auto-start`; see sim/fake_agv/README.md for faults)
- Backend: `.\scripts\backend.ps1` (with `.\scripts\sim.ps1` running); API docs http://127.0.0.1:8470/api/v1/docs
- Firmware: `cd firmware\agv_mega; ..\..\.venv\Scripts\pio.exe test -e native` / `pio run -e mega`
- UI: `cd ui; npm run tauri dev` (desktop) or `npm run dev` → http://127.0.0.1:1420 (browser); needs backend + sim running
- Tests: `.\scripts\test.ps1` (all Python parts, interface check, firmware format + native tests + Mega build)
- Robot: `.\scripts\robot.ps1 test` (needs Docker Desktop; `robot.ps1 image` after Dockerfile changes). Base driver logic without ROS: `.\scripts\test.ps1 -Only robot`. Headless SLAM + Nav2 goal check: `.\scripts\robot.ps1 sim-nav`. arm64 Pi image: `.\scripts\robot.ps1 pi-image`. Agent end to end: `.\scripts\robot.ps1 sim-agent`. Full simulated AGV for the Windows backend/UI: `.\scripts\robot.ps1 sim-serve`, then `$env:FCS_ZENOH_CONNECT = "tcp/127.0.0.1:7448"; .\scripts\backend.ps1` (and `npm run dev` in ui/); REST flow check: `scripts/agent_backend_e2e.py --data server\data`
