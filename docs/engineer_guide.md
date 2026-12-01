# Engineer guide — Fleet Control Station

For the engineers who install, commission, tune, update and troubleshoot an FCS site. Operators: see
[operator_manual.md](operator_manual.md). Developers: [dev_setup_windows.md](dev_setup_windows.md) and the
repository's `CLAUDE.md`.

## 1. The system in one page

| Part | Runs on | Job |
|---|---|---|
| AGV stack | Raspberry Pi 5 per AGV, Docker container `fcs/agv-pi` (ROS 2 Jazzy) | localization, navigation (Nav2), missions, traffic with the other AGVs, cameras and detection, the fleet API |
| Arduino Mega | per AGV | safety chain (contactor, E-stop, bumpers, sonar stop, 200 ms Pi heartbeat watchdog), steering, sensors, lights |
| Backend `FCSBackend` | the site PC (Windows service) | registry, REST API, telemetry to the app, audit log, maps / routes / missions / parameters, AGV journal upload |
| Desktop app | the site PC (and LAN browsers if enabled) | everything people do |

- AGVs talk to each other directly (peer-to-peer, `rmw_zenoh`) for zone locks, following and passing. The PC is
  **not** in that loop. They also talk to the PC (fleet API over Zenoh) for monitoring and commands.
- **The AGVs work without the PC.** Missions, traffic and safety continue; the PC catches up on everything the AGVs
  recorded once it is back (Replay, logs, audit).
- Safety never depends on the PC, the network or the Pi: the Mega opens the motor contactor by itself. See §9.

Specs for depth: [architecture.md](architecture.md), [traffic_protocol.md](traffic_protocol.md),
[fleet_api.md](fleet_api.md), [backend_api.md](backend_api.md), [route_graph_format.md](route_graph_format.md),
[mission_format.md](mission_format.md), [tuning.md](tuning.md).

## 2. Install the site PC

Windows 10/11 x64, admin rights for the install. Steps and file locations: [deploy/README.md](../deploy/README.md)
§Windows PC. In short:

1. Run `Fleet Control Station_<version>_x64_en-US.msi`. It installs the app and the **FCSBackend** service and
   starts it. The installer is not code-signed yet, so SmartScreen warns: choose "More info, Run anyway".
2. Open `C:\ProgramData\FCS\fcs_server.toml` (written on the first start) and set the site values:
   - `zenoh_multicast_scouting = true` if multicast works on the site network (AGVs found by themselves); else
     `zenoh_connect = ["tcp/<agv-ip>:7447", ...]` for each AGV (Zenoh peers form a mesh: one reachable AGV is
     enough to start, all are better);
   - `bind_host = "0.0.0.0"` only if browsers on the LAN should open the UI. Then allow TCP 8470 in the Windows
     firewall;
   - every key is explained in `server\config\fcs_server.example.toml` (source) and defaults are safe.
   Then `Restart-Service FCSBackend`.
3. Start the app, sign in as `admin` with the password from `C:\ProgramData\FCS\data\initial_admin_password.txt`.
   Change it (Settings → Users), create named users for every person (no shared accounts: the audit log names
   people), and delete the password file.
4. Time: make the PC the time source for the AGVs (records carry the AGV clock):
   `w32tm /config /reliable:yes /syncfromflags:manual /update`, `Set-Service W32Time -StartupType Automatic`,
   `Restart-Service W32Time`, and allow UDP 123 in.
5. Take a first backup (Settings → Backup) to check the path works.

Linux PC instead: `sudo apt install ./fcs-backend_<ver>_amd64.deb` (+ the app `.deb`); config
`/etc/fcs/fcs_server.toml`, data `/var/lib/fcs-server`, `journalctl -u fcs-backend`.

## 3. Install an AGV

Do the hardware bring-up first ([hardware_bringup.md](hardware_bringup.md)). Then, on a Pi 5 with 64-bit Raspberry
Pi OS (bookworm) or Ubuntu 24.04:

```bash
sudo ./setup.sh --agv-id 3 --image-tar agv-pi.tar --pc-ntp <pc-ip> \
     --nm-profile agv-wired.nmconnection --nm-profile agv-wifi.nmconnection \
     --hailort-deb hailort_<ver>_arm64.deb --hailort-deb hailort-pcie-driver_<ver>_all.deb
sudo reboot
```

`deploy/pi/` holds `setup.sh`, the udev rules, `pi.compose.yaml` and the network profile examples; the image tar
comes from `scripts\robot.ps1 pi-image` on a build PC. `--dry-run` prints every step without changing anything.
Each AGV needs a unique id (1–999); it becomes its name `AGV-03` and its ROS namespace `/agv_03`.

After the reboot: the AGV appears in the app (Booting → Homing → Idle). Check Diagnostics → Health: every line OK,
and run **Self-test**.

## 4. Commission the site

Do these in order; each step is published from the PC to the AGVs and stored on them.

1. **Roster** (Settings → Site roster): list every AGV id of the site. Zone locks need a majority of the active
   roster to agree, so keep it current; mark a broken AGV *out of service* so it no longer blocks zones (only when
   it is physically out of the way).
2. **Map** (Map Studio): pick an AGV, **Start mapping**, drive it slowly through the whole floor by hand (Manual
   screen), **Stop and save**. Or import a map image (PNG, resolution, origin). Publish the map to all AGVs with
   **activate**. Check that every AGV localizes (Fleet: localization quality, position on the map).
3. **Route graph** (Map Studio → Route editor): stations, chargers, docks and waypoints as nodes; lanes between
   them with width, direction (one-way / two-way), speed limit and passing.
   - **Passing** needs a lane at least **3.6 m** wide (two AGVs side by side with 0.3 m between them). Narrower
     lanes queue.
   - **Lock zones**: give every crossing and every narrow two-way aisle a lock zone (lanes with the same
     `lock_zone_id`). Validation warns about narrow two-way lanes without a zone: two AGVs meeting head-on there
     would block each other.
   - Validate, save, publish to all AGVs.
4. **Docks and chargers**: put the dock marker plate where the dock node says (see the bring-up checklist), drive an
   AGV to it with a mission step `dock` and check it docks and charges.
5. **Missions** (Missions screen): build the programs (steps refer to the route graph's nodes), Validate, Save,
   Publish to the AGVs that run them. Add a "charge when low" rule for long loops.
6. **Detection rules** (Settings → Detection rules): e.g. person within 3 m ahead → slow to 0.2 m/s; forklift within
   5 m → stop. Rules only add restrictions on top of the safety layers.
7. **Tuning and calibration** (Tuning screen, per AGV): run the wizards in this order: IMU bias → odometry linear →
   odometry angular → LiDAR mounting → steering zero → camera intrinsics (motor step response once the hub-motor
   gains exist). Each wizard proposes values; save them as a new parameter version (see §6).
8. Run the [pilot test plan](pilot_test_plan.md).

## 5. Running the fleet day to day

Engineer-only actions in the app:

- **Release E-stop** (side panel; asks to confirm): the AGV goes Idle with motion **disabled**. Then **Enable
  motion** and **Resume** or restart the mission. It never resumes by itself.
- **Clear faults** (side panel, shown while Fault / E-stop / Homing): sends a fault clear to the Arduino. Latched
  faults (bumper, heartbeat lost, Arduino link) need it once the cause is gone. Then enable motion and resume.
- **Home steering**: if homing failed or the steering lost its reference.
- **Self-test** (Diagnostics → Health): health checklist of base driver, Arduino link, motors, LiDAR, IMU,
  navigation, cameras, detector, battery, disk, temperature.

Recovery after the typical failures (all tested in simulation, P4.1):

| Event | AGV behaviour | You do |
|---|---|---|
| Wi-Fi lost (one AGV or all) | keeps its mission; enters no lock zone while it cannot confirm the zone is free; others hold off for 30 s, then continue away from it | restore the network; everything recovers by itself |
| PC / backend off | missions continue; manual control ends 10 s after the PC goes quiet | start the PC; it uploads what it missed (Replay → Upload status) |
| Pi reboot | Mega stops the motors (heartbeat watchdog); after boot: Fault (HEARTBEAT-LOST), zone it stands in stays blocked for others | Clear faults, Enable motion, start the mission again |
| Arduino USB link lost | stops at once, Fault + ARDUINO-LINK, no auto-resume when the link returns | fix the cable, Clear faults, Enable motion, Resume |
| AGV agent hung | others treat it as occupying its last zone; after 30 s they continue elsewhere | restart the stack (`docker compose -f /opt/fcs/pi.compose.yaml restart`) or the Pi; then as after a reboot |
| AGV broken down in a lane | followers queue; with passing they pass after 10 s; without, TRAFFIC-BLOCKED after 60 s and reroute if possible | tow it out with its E-stop pressed; mark it out of service in the roster if it stays down |

Look things up: Diagnostics (health, faults with fix steps, AGV logs with export, events, the fault library),
Replay (what happened and when, also while the PC was off), the audit log (`GET /api/v1/audit`, admin).

## 6. Parameters and calibration

Tuning screen, per AGV: parameters by group with units and limits; edit, **Save** = a new version on the PC,
published to the AGV. Live values apply at once, the rest at the next stack start (the screen says which).
**Rollback** publishes an old version again as a new version. The AGV never changes its own parameters; wizards
only propose. Details: [tuning.md](tuning.md).

Never raise the safety limits above the site's risk assessment: 0.5 m/s, 0.44 m/s², manual 0.3 m/s are the
defaults, and no code path exceeds the configured limits.

## 7. Updates

- **PC:** install the newer `.msi` over the old one (the service is stopped, replaced, started; data stays). Back up
  first.
- **AGV software:** copy the new image tar to the Pi, `docker load -i agv-pi.tar`, then
  `docker compose -f /opt/fcs/pi.compose.yaml up -d` (or run `setup.sh` again: it is idempotent). Do one AGV, check
  it, then the rest. Stored maps, routes, missions and parameters stay in `/var/lib/fcs`.
- **Arduino firmware:** `pio run -e mega -t upload` from the `firmware/agv_mega` folder of the matching release.
  **TODO(hardware):** the on-site flashing path (through the Pi with avrdude, or a laptop on the Mega's USB) is not
  decided yet. After flashing: homing and the safety checks of the bring-up checklist §4.
- Mixed versions: the fleet API is versioned; AGVs and PC of the same release are tested together. Update the PC
  first, then the AGVs.

## 8. Backup and restore

| What | How |
|---|---|
| PC (database, users, audit log, maps, routes, missions, parameters, uploaded AGV journals, sign-in secret, config) | Settings → Backup, or `fcs-backend backup --out D:\backups` (safe while running). Restore: `Stop-Service FCSBackend`, `fcs-backend restore FILE.zip --config C:\ProgramData\FCS\fcs_server.toml`, `Start-Service FCSBackend` |
| AGV (config store, maps, last pose, settings) | `sudo deploy/pi/backup.sh OUT_DIR` (add `--with-journal` for its full log); restore with `restore.sh FILE.tar.gz` |

Back up the PC weekly and before every update; keep copies off the PC. An AGV can also be refilled from the PC by
publishing the map, route graph, missions, parameters, roster and detection rules again.

## 9. Safety rules (never weaken)

1. Safety never depends on the PC or the network; the hardware E-stop chain and the Arduino watchdog work without
   the Pi.
2. The Arduino opens the motor contactor on: bumper hit, a sonar range under the stop distance while moving, Pi
   heartbeat lost for 200 ms, or an E-stop input.
3. The base driver commands zero speed if no velocity command arrives for 300 ms (manual) or 500 ms (autonomous).
4. A soft E-stop latches and is released only deliberately by an engineer or admin; the AGV never auto-resumes.
5. Manual control: 300 ms dead-man, 0.3 m/s top speed by default, one controller per AGV.
6. Default limits 0.5 m/s, 0.44 m/s²; no code path exceeds the configured limits.
7. An AGV never enters a lock zone it cannot confirm is free.
8. Every state change and command is audited with user and time.

Test changes in the simulator, never by bypassing a safety function on a real AGV.

## 10. Troubleshooting

| Symptom | Check |
|---|---|
| AGV never appears in the app | Pi on the network? `docker compose -f /opt/fcs/pi.compose.yaml ps` / `logs`; PC config: multicast or `zenoh_connect` to the AGV's IP:7447; firewalls |
| AGV stuck in Booting | base driver or navigation not up: Diagnostics → Health; after 90 s it goes to Fault with the reason |
| AGV stuck in Homing | steering homing failed: check the home sensors, **Home steering** |
| Fault ARDUINO-LINK | USB cable / udev name `/dev/agv_mega`; `ls -l /dev/agv_*` on the Pi |
| Poor localization (low %) | the map no longer matches the floor (moved racks): map again or update the map; set the pose with a goal from a known station |
| AGVs wait at zones for ever | an AGV is offline / stale or gone while it held or stood in the zone. Bring it back, or mark it out of service in the roster once it is physically clear |
| Missions refused | "unknown mission": publish it; "does not fit route graph": publish the route graph first; battery below 10 % |
| No video | camera connected (`/dev/video*`), Diagnostics → cameras; WebRTC needs UDP 8189 and TCP 8889 from the PC to the AGV |
| Detections missing / CPU fallback | HAILO-FAIL: HailoRT installed? (`--hailort-deb`), model files in `/var/lib/fcs/models` (see the bring-up checklist) |
| Replay empty for a time | the AGVs upload when online: Replay → Upload status (behind / lost records); AGV clocks (NTP) |
| UI slow or "No connection" banner | the backend service: `Get-Service FCSBackend`, `C:\ProgramData\FCS\logs\backend.log` |

## Appendix: the engineer tools in the app (UI Transformation, 2026-12)

- **Map Studio → Route editor:** the floating palette on the map holds Select / Node / Lane and undo / redo. Lanes
  are drawn to scale (true width), lock-zone lanes are violet, lanes that allow passing have green edges, and dashed
  guides appear when the selected node lines up with another node (0.05 m snap). Validation messages are cards on
  the right; the nodes and lanes they name are outlined on the map (errors red, warnings amber). Publishing shows a
  spinner and then a tick or a cross per AGV.

  ![Route editor](images/ui/map-studio.png)

- **Diagnostics → Health:** the health score (0-100 from the health checks, capped by active faults: a warning fault
  keeps it below 85, an error below 45), the 3D model with the faulty part glowing, CPU / temperature / memory /
  disk rings, the component list and the self-test, whose result lines appear one by one. Faults are cards with
  numbered fix steps.

  ![Diagnostics](images/ui/diagnostics.png)

- **Tuning → Calibration wizards:** a step bar (take control → choose → run → measure → result), the 3D model
  highlights the part being calibrated, large live plots, and a clear "Calibration complete" state before you copy
  the proposal into the parameter draft and save a version (rollback stays in Versions).
- Appearance, sound (alarm volume: admin only) and 3D quality are described in the operator manual, section 10.

