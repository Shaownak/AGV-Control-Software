# Mission program format (v1)

A mission program is an ordered list of steps plus rules that the AGV runs **on its own** from local
storage (`/data/missions/<mission_id>.yaml`). Built in the Missions screen, validated against the active
route graph, published over the fleet API. Same structure in YAML, Pydantic (`fleet_api.models.MissionProgram`)
and ROS msg (`agv_interfaces/MissionProgram`).

## 1. YAML

```yaml
format: fcs.mission
format_version: 1
mission_id: loop_a
version: 3
name: "Station loop A"
route_graph_id: hall_a          # graph the node ids refer to
checksum: 9ac2...               # sha256, same rule as route graphs
steps:
  - {type: go_to, target: S1}
  - {type: wait_for_signal, target: s1_loaded, timeout_s: 600}
  - {type: go_to, target: S2, loaded_after: false}
  - {type: wait_s, value: 20}
  - {type: loop, value: 0}       # 0 = forever; jumps back to step 0
rules:
  - {type: charge_below_pct, value: 25, target: C1, resume_above_pct: 80}
```

## 2. Steps

| `type` | Fields | Behaviour |
|---|---|---|
| `go_to` | `target` node id; optional `loaded_after` | plan over the route graph and drive (acquiring zone locks); `loaded_after` sets the payload flag once arrived |
| `wait_s` | `value` seconds (0–86 400) | wait in place |
| `wait_for_signal` | `target` signal name; optional `timeout_s` (default 0 = forever) | wait until the signal is set (button on the UI, PLC/IO input later, or fleet API `signal` command); timeout ⇒ alarm `MISSION-SIGNAL-TIMEOUT` and keep waiting |
| `dock` | `target` charger / dock node id | reserve it (lock `dock:<id>` among the AGVs; wait while another AGV has it), drive the lanes to the staging pose 0.7 m before the dock node, dock on the marker (Nav2 docking server); a charger node: stand on it. The next motion undocks first and frees the reservation |
| `charge_until_pct` | `value` percent (1–100) | stay docked until battery ≥ value; when not at a charger, reserve the nearest free one and go there first. No charging current after 30 s ⇒ alarm `CHARGE-FAILED` (keeps waiting) |
| `loop` | `value` count (0 = forever) | jump back to step 0; must be the last step |

## 3. Rules

| `type` | Fields | Behaviour |
|---|---|---|
| `charge_below_pct` | `value` %, `target` charger/dock node (empty = nearest), `resume_above_pct` (default 80) | checked at each step boundary; when battery < value, finish the current step, go dock and charge to `resume_above_pct`, then continue with the next step |

A failed docking raises `DOCK-FAILED` and ends the run.

Without a mission, the AGV's battery policy (agent parameters `auto_charge`, `auto_charge_below_pct` = 25,
`auto_charge_resume_pct` = 80, `auto_charge_quiet_s` = 60, `min_start_pct` = 10) sends an idle AGV below 25 % to
the nearest free charger. It only does so with motion enabled and after 60 s without a state change or operator
command. Below 10 % new missions are refused (goals at a charger stay allowed).

## 4. Validation

1. Schema and ranges; at least one step; `loop` only as last step.
2. Every `target` node exists in `route_graph_id` and has the right type (`dock` → dock node,
   `charge_below_pct.target` → charger or dock).
3. Every `go_to` target is reachable from the previous target.
4. Checksum and versioning follow `route_graph_format.md` §3–4.

## 5. Runtime

- Progress reported in `AgvStatus.mission_id/mission_step` and fleet API `status`.
- PC off: the program keeps running. Pause/resume/cancel come from the UI (audited).
- Soft E-stop aborts the current step; after release the AGV stays IDLE (never auto-resumes); an operator
  restarts or resumes the mission explicitly.
