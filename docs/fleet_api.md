# Fleet API (v1) — PC ↔ AGV over Zenoh

The fleet API is the **only** interface between the PC and the AGVs. It is ROS-free: Zenoh (peer mode,
no router) with **MessagePack** payloads whose schemas are the Pydantic models in `fleet_api/`. It is
implemented by the AGV agent's ROS bridge, by `sim/fake_agv`, and consumed by `server/fcs_server`
(zenoh-python only).

## 1. Conventions

- **AGV id:** integer 1–999. Key segment = id zero-padded to at least 2 digits (`7` → `07`, `123` → `123`);
  ROS namespace on the robot = `/agv_<segment>`. Helpers: `fleet_api.keys`.
- **Envelope:** every message is a MessagePack map that contains
  `v` (int, schema major version, currently **1**), `stamp` (float, Unix seconds, sender clock) and,
  for AGV-originated messages, `agv_id`.
- **Compatibility:** receivers reject a different major `v` (`SchemaVersionError`) and ignore unknown
  fields; new fields are always added with defaults (minor, compatible change). Breaking change ⇒ `v` + 1.
- **Units:** SI (m, s, rad); field names carry the unit when not SI (`battery_pct`, `rssi_dbm`, `ranges_mm`).
- **Enums** travel as strings (e.g. `"IDLE"`). Binary blobs (map images, log archives) as MessagePack bin.
- **Clocks:** AGVs and PC sync with NTP/chrony on the site network; the PC also measures RTT with `ping`.

## 2. Key expressions

### AGV → PC (publications)

| Key | Model | Rate |
|---|---|---|
| `fcs/agv/<id>/info` | `AgvInfo` | 1 Hz and on change |
| `fcs/agv/<id>/status` | `AgvStatus` | **10 Hz** |
| `fcs/agv/<id>/path` | `PathMsg` | 1 Hz and on change |
| `fcs/agv/<id>/scan` | `ScanMsg` (≤ 360 points) | 5 Hz |
| `fcs/agv/<id>/live_map` | `LiveMapMsg` (gray PNG, resolution, origin) | on every SLAM map update (about 2 s), only while mapping |
| `fcs/agv/<id>/sonar` | `SonarMsg` | ~4 Hz |
| `fcs/agv/<id>/health` | `HealthReport` | 1 Hz |
| `fcs/agv/<id>/alarm` | `AlarmMsg` | on raise/clear; active alarms re-sent every 10 s |
| `fcs/agv/<id>/event` | `EventMsg` | on state change, mission progress, command executed |
| `fcs/agv/<id>/detections/<camera>` | `DetectionsMsg` | ≤ 5 Hz |
| `fcs/agv/<id>/log` | `LogRecord` | live log stream (level ≥ `info`) |
| liveliness `fcs/agv/<id>/alive` | — | Zenoh liveliness token, held while the agent runs |

The PC marks an AGV `OFFLINE` when its liveliness token disappears or no `status` arrived for
`offline_timeout_s` (default 3 s). Stale data is shown as stale, never dropped silently.

### PC → AGV (publications)

| Key | Model | Rate |
|---|---|---|
| `fcs/agv/<id>/teleop` | `TeleopMsg` | 20 Hz while driving; AGV dead-man 300 ms |
| `fcs/fleet/stop_all` | `StopAllMsg` | on STOP ALL, repeated 5× at 10 Hz |
| `fcs/pc/heartbeat` | `PcHeartbeat` | 1 Hz (informational — AGVs keep working without it; auto mapping stops when no heartbeat with `apps` > 0 came for 5 s, `apps` = open app windows; `instance_id` is new at every backend start, and manual control ends once the granting instance is silent for 10 s) |

### Queryables on the AGV (PC issues `get` with a payload)

| Key | Request → Reply | Use |
|---|---|---|
| `fcs/agv/<id>/cmd` | `CommandRequest` → `CommandReply` | state and motion commands (§3) |
| `fcs/agv/<id>/config` | `ConfigRequest` → `ConfigReply` | get/put/list maps, route graphs, missions, params, detection rules, roster |
| `fcs/agv/<id>/logs` | `LogQuery` → one or more `LogChunk` | live log buffer of the agent (fallback log viewer) |
| `fcs/agv/<id>/journal` | `JournalQuery` → `JournalChunk` | log upload and sync after reconnect, replay (§7) |
| `fcs/agv/<id>/video` | `VideoRequest` → `VideoReply` | start/keepalive/stop the WebRTC stream |

Query timeout on the PC: 2 s for `cmd`, 30 s for `config`, `logs` and `journal`.

## 3. Commands (`CommandRequest.command`)

Every request carries `request_id` (UUID), `user`, `role`. The AGV re-checks role and safety rules, writes
the result to its local audit log and emits an `EventMsg`. The backend also audits it.

| Command | Params | Min. role | Notes |
|---|---|---|---|
| `ping` | — | operator | RTT measurement |
| `enable_motion` / `disable_motion` | — | operator | |
| `pause` / `resume` | — | operator | resume never releases an E-stop |
| `soft_estop` | — | operator | latches |
| `release_estop` | — | **engineer** | AGV goes to IDLE, never auto-resumes |
| `clear_faults` | — | engineer | |
| `set_speed_limit` | `speed_limit_m_s` | operator | clamped to the configured max (0.5) |
| `goto_node` | `node_id` | operator | |
| `goto_pose` | `x`, `y`, `theta` | operator | |
| `start_mission` / `cancel_mission` | `mission_id` | operator | |
| `signal` | `name` | operator | for `wait_for_signal` steps |
| `set_loaded` | `loaded` | operator | |
| `acquire_control` / `release_control` | `session_id` | operator | exclusive manual-control lock |
| `start_mapping` / `stop_mapping` | `auto` (optional) / `map_id`, `name` | engineer | slam_toolbox. `auto: true`: the AGV explores by itself (state `RUNNING_MISSION`); needs self-driving, motion enabled, state IDLE and an open app. `cancel_mission` or `pause` ends the driving and keeps the map |
| `home_steering` | `module_mask` | engineer | |
| `self_test` | `checks` | engineer | reply carries a `HealthReport` |
| `calibrate` | `action` (start/next/input/cancel/status), `session_id`, `procedure`, `inputs` | engineer | calibration wizard inside manual control (control holder only); reply `data.calibration` = wizard status (docs/tuning.md §4) |
| `reboot` | — | admin | Pi reboot |

`CommandReply`: `request_id`, `ok`, `message`, `state` (after the command), optional `data` map.

## 4. Teleop

`TeleopMsg`: `session_id`, `seq`, `vx`, `vy`, `wz`, `deadman` (bool). The AGV accepts it only if
`session_id` holds the control lock (`acquire_control`) and the AGV is in `MANUAL`. It clamps to the manual
limit (0.3 m/s default) and sends zero if no message arrives for 300 ms or `deadman` is false.

## 5. Models (summary — source of truth is `fleet_api/fleet_api/models.py`)

- `AgvInfo`: name, model, sw/fw versions, capabilities, cameras, `link`.
- `AgvStatus`: `mapping` (true while SLAM builds a map), `auto_map` (`off`, `starting`, `running`, `done`, `stopped`) and `auto_map_note` (what it is doing or why it stopped), `state` (`AgvState`), `pose {x, y, theta}`, `velocity {vx, vy, wz}`, `battery {pct, voltage_v,
  current_a, charging}`, `motion_enabled`, `estop_latched`, `speed_limit_m_s`, `map_id`,
  `route_graph_version`, `mission {mission_id, step, step_count, state}`, `current_node`, `current_lane`,
  `loaded`, `localization_score`, `fault_bits`, `active_alarms`, `control_session`, `link {type, rssi_dbm,
  ip}`, `steering_rad [2]`.
- `PathMsg`: `poses [{x, y, theta}]` (downsampled to ≤ 200).
- `ScanMsg`: `angle_min`, `angle_increment`, `ranges_mm [u16]` (0 = no return), `pose` at capture.
- `SonarMsg`: `ranges_mm [8]` (0 = no echo).
- `HealthReport`: `checks [{name, level, message, value}]`, cpu/mem/disk/temperature/uptime.
- `AlarmMsg`: `code`, `severity` (`info|warning|error|critical`), `message`, `suggested_fix`, `active`.
- `EventMsg`: `kind`, `message`, `user`, `data`.
- `DetectionsMsg`: `camera`, `image_width`, `image_height`, `detections [{class_name, score, x, y, w, h,
  range_m}]` (pixel boxes, top-left origin).
- `MapDoc` (`fleet_api/maps.py`, config kind `map`): ROS map_server conventions — 8-bit grayscale PNG,
  `resolution_m`, `origin`, `occupied_thresh` 0.65, `free_thresh` 0.196, checksum over metadata + image hash.
  `stop_mapping {map_id, name}` makes the AGV save its SLAM map under that id; the PC then `get`s it.
- `ConfigRequest`: `op` (`get|put|list|activate`), `kind` (`map|route_graph|mission|params|detection_rules|
  roster`), `doc_id`, `version`, `force`, `body` (map or bin). `ConfigReply`: `ok`, `message`, `doc_id`,
  `version`, `checksum`, `body`, `items`.
- `LogQuery` / `LogChunk` / `LogRecord`: time window, min level, records `{stamp, level, source, message}`,
  `more` flag for paging.
- `VideoRequest` (`camera`, `action: start|keepalive|stop`) / `VideoReply` (`ok`, `whep_url`, `message`).
  Stream stops 15 s after the last keepalive.
- `JournalQuery` (`after_seq`, `max_records` ≤ 5000, `kinds`) / `JournalChunk` (`journal_id`, `first_seq`,
  `last_seq`, `records`, `more`); `JournalRecord` = `seq`, `stamp`, `kind` (`event|log|track`) and one of `event`
  (`JournalEvent`: kind, message, user, data), `log` (`LogRecord`), `track` (`TrackSample`: x, y, theta, state,
  speed_m_s, battery_pct, map_id, mission_id, step).

## 6. Security

Zenoh traffic stays on the site network (isolated VLAN recommended). Phase 4 adds Zenoh TLS + access
control (`TODO`). Role checks happen in the backend **and** again on the AGV for `release_estop`, `reboot`,
mapping and calibration commands.

## 7. Journal: log upload and sync after reconnect (P4.2)

Every AGV keeps a durable journal on its own disk (`fleet_api.journal`, `/data/journal` on the Pi): every event,
every log record at or above `journal_min_level` (info) and a track sample every 1 s while moving, every 10 s while
standing and at every state change. It records with or without a PC.

- Records have a `seq` that increases by 1. The PC keeps a cursor per AGV and asks for `seq > cursor` every 5 s
  while the AGV is online, and at once when it comes online. After a PC outage the cursor is simply behind, and the
  AGV uploads what the PC missed. The upload is read-only on the AGV and never touches a running mission.
- `journal_id` is new whenever the journal is recreated (wiped disk): the PC starts that AGV over at seq 0.
- Storage: JSON-lines segments of 4 MB, 200 MB in total (oldest segments deleted, about 15 days). `first_seq` tells
  the PC when records were rotated out before it read them; it counts them as lost and notes it.
- Events that also arrived live are stored once (same AGV, stamp, kind and message). State changes from the journal
  go to the audit log, so changes made while the PC was off are audited once it is back (rule 8).
