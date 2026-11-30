# Pilot test plan — first site

Goal: show on the real site, with real AGVs and real operators, that the fleet runs its missions safely and
reliably, keeps running without the PC, and that people can operate and recover it with the documents alone. Every
case below has been passed in simulation (P3.7 scenarios, P4.1 failure injection, 8 h soak); the pilot repeats
them on hardware.

## 1. Scope

| Item | Plan |
|---|---|
| AGVs | 3 (minimum for majority zone locks with one AGV out); more once stable |
| Area | one hall section with at least one crossing (lock zone), one narrow two-way aisle (lock zone), one passing lane ≥ 3.6 m wide, 4+ stations, 1 charger / dock |
| Duration | week 1: commissioning + cases A–E on day shifts; week 2: endurance (case F), 5 shifts |
| People | pilot lead (engineer), one safety officer with authority to stop the pilot, 2+ trained operators per shift |
| Speed | start at 0.3 m/s autonomous; go to the 0.5 m/s default only after week 1 passes |

Out of scope: production throughput targets, mixed traffic with forklifts in the same aisles (except case A9 with a
controlled forklift), PLC / IO signals (signals are sent from the UI).

## 2. Entry criteria (all must hold)

- [ ] Every pilot AGV has a signed [hardware bring-up checklist](hardware_bringup.md), including §4 safety sign-off.
- [ ] Site risk assessment done and approved for the pilot speeds; walkways marked; hardware E-stops reachable.
- [ ] PC installed from the `.msi` ([engineer_guide.md](engineer_guide.md) §2); named users for every person; NTP
      from the PC to the AGVs (offset < 50 ms); first PC and AGV backups taken.
- [ ] Map, route graph (lock zones on the crossing and the narrow aisle, passing lane marked), missions, roster and
      detection rules published to all AGVs ([engineer_guide.md](engineer_guide.md) §4).
- [ ] Operators trained with the [operator manual](operator_manual.md): STOP ALL, hardware E-stops, pause / resume,
      start / cancel missions, manual drive, reading alarms; each operator has done one recovery under supervision.
- [ ] Open blockers in `progress.md` that affect the pilot are closed or have a written workaround (hub motor driver,
      pin map, measurements, dock design, detection model; code signing is not needed for the pilot).

## 3. Test cases

Record for every run: date, time, AGVs, software versions, result (pass / fail), observations, Replay time window
(for later review). A failed **A** case stops the pilot until fixed and re-tested.

### A. Safety (day 1, and A1–A4 again every morning per AGV)

| # | Case | Pass |
|---|---|---|
| A1 | Hardware E-stop pressed while an AGV runs a mission | stops at once; no restart until released + faults cleared + motion enabled by an engineer; event in the audit log |
| A2 | Bumper hit (soft target) while driving | stops, latches as A1 |
| A3 | STOP ALL with 3 AGVs running | all three latch a soft E-stop; an operator cannot release; an engineer releases each; none resumes by itself |
| A4 | Esc / side-panel E-stop on the selected AGV | latches; same release rules |
| A5 | Person steps into the path 3 m ahead (trained staff, at 0.3 m/s first) | slows, stops at ≥ 1 m, continues by itself after the person leaves; DETECTION-STOP alarm while stopped |
| A6 | Obstacle the LiDAR cannot see (glass panel, low box) | sonar / collision monitor stops the AGV |
| A7 | Manual drive: release the joystick at top speed | stops within 0.3 s; speed never above 0.3 m/s |
| A8 | Pi stack stopped while driving (`docker compose stop`) | contactor opens within 200 ms; Fault after restart; no motion until cleared and enabled |
| A9 | Controlled forklift crossing ahead (if the forklift rule is configured) | the stop rule holds the AGV while the forklift is in range |

### B. Missions and traffic

| # | Case | Pass |
|---|---|---|
| B1 | Each AGV runs its mission loop for 1 h | stations reached in order; no operator help; progress shown live |
| B2 | Two AGVs reach the crossing at the same time | one waits at the stop line, the other passes, then the second; never both in the zone |
| B3 | Fast AGV behind a slow one in the passing lane | overtakes with ≥ 0.25 m between them and merges back |
| B4 | Same in a lane without passing | follows at ≥ 1.4 m, never overtakes |
| B5 | Narrow two-way aisle requested from both ends | one at a time; no head-on meeting |
| B6 | AGV stopped in a lane (E-stop pressed) with a follower | passing lane: follower passes after 10 s; otherwise TRAFFIC-BLOCKED after 60 s and reroute (if the graph allows) |
| B7 | Mission with "charge when low" rule, battery forced low (or long run) | goes to the charger, docks, charges, continues the mission |
| B8 | "Wait for signal" step | waits; continues when the operator sends the signal; MISSION-SIGNAL-TIMEOUT alarm when configured and late |
| B9 | Pause / resume / cancel from the Missions screen and the Fleet side panel | each acts within 1 s and is audited |

### C. Failures on the real fleet (repeat of P4.1)

| # | Case | Pass |
|---|---|---|
| C1 | Switch off the AGVs' Wi-Fi access point for 60 s during mission loops | AGVs keep driving where no zone is needed and wait at zone entrances; no AGV enters a zone it cannot confirm; all continue after the AP is back |
| C2 | Same for one AGV only (unplug its Wi-Fi / move it out of coverage) | the others hold off zones for 30 s while it is silent, then continue away from it; it recovers |
| C3 | Kill the backend service during manual drive (`Stop-Service FCSBackend`) | AGV stops (dead-man); control ends after 10 s; after `Start-Service` the same user can take control again; missions on other AGVs never notice |
| C4 | Reboot a Pi while its AGV stands in a lock zone | nobody enters the zone; the AGV boots into Fault; after clear + enable + start it leaves the zone first |
| C5 | Unplug the Mega USB while driving, plug back after 15 s | stops at once, Fault + ARDUINO-LINK; stays stopped after the link returns; clear + enable + resume continues the mission |
| C6 | Freeze one AGV's software (`docker pause`) while parked | others wait 30 s, then continue on routes away from it |
| C7 | Cable pull on an AGV with wired + Wi-Fi | link failover event; the AGV does not stop |

### D. PC off and catch-up (repeat of P4.2)

| # | Case | Pass |
|---|---|---|
| D1 | Shut the PC down for 1 h while 3 AGVs run missions | missions continue the whole hour |
| D2 | Start the PC | within a few minutes Replay → Upload status shows every AGV caught up (behind 0, lost 0); the missions are not disturbed |
| D3 | Replay the hour | tracks and events of all AGVs are there; state changes made during the hour are in the audit log |
| D4 | Restore the PC from yesterday's backup on a spare PC (optional) | users, maps, routes, missions and the audit log are there; AGVs appear |

### E. Operations

| # | Case | Pass |
|---|---|---|
| E1 | An operator who did not build the system handles a bumper stop and an E-stop with the operator manual only | recovered correctly, calling an engineer for the release / fault clear |
| E2 | Alarm handling over a shift | every alarm acknowledged; causes understood from the fix text / fault library |
| E3 | A new mission built, validated, published and started by an engineer during the shift | runs first time, or the validation explains why not |
| E4 | Parameter change and rollback on one AGV (e.g. speed limit in the catalog) | new version active; rollback restores the old values |
| E5 | Backup of the PC and one AGV | files written; checksum verified |

### F. Endurance (week 2)

5 shifts with the pilot missions on all AGVs, operators as in production, the PC off for at least 2 h of one shift.

## 4. Metrics (collected daily from the app, the audit log and Replay)

| Metric | Target for exit |
|---|---|
| Collisions, contacts with people or objects | **0** |
| Safety-relevant incidents (near misses, unexpected motion, a zone entered by two AGVs) | **0** |
| Mission availability (time running or waiting on purpose / scheduled time) | ≥ 95 % in week 2 |
| Operator interventions per AGV and shift (excluding planned starts) | ≤ 2, trending down |
| Stops by cause (detection, sonar, bumper, traffic wait, fault) | logged; each fault explained |
| Longest traffic wait at a zone | ≤ 3 min without a blocked AGV |
| Mean time to recover from a fault (alarm to running again) | ≤ 5 min with the manual |
| Localization quality | no LOCALIZATION-LOST on the pilot routes |
| AGV journal upload after PC off | caught up, 0 lost records |
| Odometry / docking repeatability | as recorded in the bring-up checklist, no drift over the week |

## 5. Daily routine

1. Morning: safety cases A1–A4 per AGV (5 min each); check the alarms from the night in Replay.
2. During the shift: operators log every intervention (time, AGV, what, why) in the pilot log.
3. End of shift: PC backup; export the AGV logs of any AGV with a fault (Diagnostics → Logs → Export); note the
   Replay windows of incidents.
4. Daily review (pilot lead, safety officer, operators): incidents, metrics, actions.

## 6. Incidents

- Any contact, near miss or unexpected motion: **STOP ALL**, hardware E-stop the AGV involved, secure the area, do
  not move the AGV, inform the safety officer. Save the Replay window and export the logs before anything is reset.
- The pilot continues only after the cause is understood, fixed and the relevant A / B cases pass again.

## 7. Exit criteria

- [ ] All A–E cases passed on the final software version (re-run after any fix).
- [ ] Week 2 endurance done with the metric targets met.
- [ ] No open safety incident; every fault in the pilot log explained, with fixes released or accepted workarounds.
- [ ] Operator manual and engineer guide updated with what the pilot taught.

Sign-off: pilot lead ____________ safety officer ____________ site manager ____________ Date ________
