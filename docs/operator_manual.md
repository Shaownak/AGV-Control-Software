# Operator manual — Fleet Control Station

For operators and shift leads who watch and run the AGV fleet from the PC. Engineers: see also
[engineer_guide.md](engineer_guide.md).

## 1. Safety first

- **Hardware E-stops are the primary safety.** Every AGV has E-stop buttons and bumpers that cut motor power
  directly, with or without the PC or the network. If in doubt, press the nearest E-stop.
- **STOP ALL** (red button, top right, always visible) puts every AGV the PC can reach into a latched soft E-stop.
  There is no confirmation: stopping is always allowed. If the PC cannot reach an AGV (network down), STOP ALL does
  not reach it either. Use its hardware E-stop.
- A soft E-stop **stays latched**. Only an engineer or admin can release it, and the AGV never drives off by
  itself afterwards: someone must enable motion and resume or restart its mission.
- The AGVs keep running their missions **without the PC**. Closing the app, a PC restart or a network outage does
  not stop them. The app is for watching, starting, pausing and stopping.
- AGVs stop by themselves for people and obstacles (LiDAR, sonar, cameras, bumpers). Do not rely on that: keep
  walkways clear and never step in front of a moving AGV.

## 2. Signing in and roles

Start **Fleet Control Station** from the Start menu and sign in with your user name and password. Your admin
creates users in Settings.

| Role | May |
|---|---|
| Operator | watch, acknowledge alarms, pause / resume / E-stop / STOP ALL, set speed limits, start / cancel missions, send signals, drive by hand |
| Engineer | everything an operator may, plus: release E-stops, clear faults, home steering, maps and routes, edit and publish missions, detection rules, roster, tuning and calibration, self-test |
| Admin | everything, plus users, backups, rebooting AGVs |

Buttons you may not use are greyed out; hovering them says which role is needed. Every command and every AGV
state change is written to the audit log with your name and the time.

## 3. The screen

- **Top bar:** site name, how many AGVs are online, active alarms (click to open them), the live indicator (green
  = connected to the backend), light/dark theme, full screen (kiosk), your user and **STOP ALL**.
- **Left rail:** Fleet, Manual, Map Studio, Missions, Tuning, Diagnostics, Replay, Settings.
- **Yellow banner "No connection to the backend":** the app lost its link to the PC backend and is reconnecting.
  Values on screen may be old and commands may not get through. The AGVs keep running. Use hardware E-stops if
  needed.

### Status colours (always with an icon and a word)

| Colour | States |
|---|---|
| Green | Running (mission), Manual |
| Blue | Idle, Booting, Homing |
| Amber | Paused, Charging |
| Red | E-stop, Fault |
| Grey | Offline; "(stale)" when no fresh data arrived for more than 1 s |

A **stale** AGV shows "Last data … ago" on its card. Treat its position and state as unknown until it is fresh
again.

## 4. Fleet screen

- **AGV cards (left):** name, status, battery (amber below 20 %), network link and signal, current mission and
  step. Click a card to select the AGV.
- **Map (centre):** the floor map, the AGVs with their heading, planned paths, and the LiDAR view of the selected
  AGV (toolbar buttons). Click an AGV to select it; drag to pan, scroll to zoom.
- **Side panel (right)** for the selected AGV:
  - speed, speed limit, motion enabled, position, localization quality, current lane / node;
  - **Pause / Resume**, **E-stop**, **Enable motion / Disable motion**, **Release E-stop** (engineer, asks to
    confirm);
  - **Clear faults** and **Home steering** (engineer) while the AGV is in Fault, E-stop or Homing;
  - **Speed limit** slider (it can only lower the AGV's configured maximum);
  - **Manual drive**, and the live **cameras** (pick front or rear; the eye button shows detections).
- **Alarms and events (bottom):** active alarms with severity, time, AGV and suggested fix. **Acknowledge** to show
  you have seen it; the alarm stays until its cause is gone. The Events tab lists state changes and commands.

### Keyboard shortcuts

| Key | Does |
|---|---|
| Space | pause / resume the selected AGV |
| Esc | soft E-stop the selected AGV (latched) |
| W / S, A / D, Q / E | manual drive (Manual screen, while you hold control) |

Shortcuts do nothing while you type in a field or while a dialog is open.

## 5. Missions

A mission is a list of steps (go to a station, wait, wait for a signal, dock, charge, loop) that an AGV stores and
runs **on its own**. Engineers build and publish missions; operators run them.

**Start a mission:** Missions screen → pick the mission on the left → in **Run**, press **Start <mission>** on the
AGV. Start is only offered when the AGV is online and has that mission stored ("<mission> on this AGV: v3").
"not stored" means an engineer must publish it first; "older than the PC" means the AGV has an older version.

**While it runs:** the AGV's line shows "mission · step n/m · state" (running, waiting, paused, …), the same as its
card on the Fleet screen.

| To | Do |
|---|---|
| hold the AGV briefly | **Pause** (Run panel, side panel or Space). It stops where it is |
| continue | **Resume** |
| end the mission | **Cancel**. The AGV becomes Idle where it is |
| release a "wait for signal" step | type the signal name in **Signal** and press the send button (all online AGVs get it) |

Low battery: missions with a charging rule go to a charger by themselves. Without a mission, an idle AGV below
25 % goes charging on its own after a quiet minute. Below 10 % new missions are refused.

## 6. Driving by hand

Manual screen → pick the AGV → **Take control**. Only one person can control an AGV at a time; the AGV must be
Idle or Paused.

- Hold the left joystick (drive) or the right one (rotate). Releasing it is the dead-man: the AGV stops within
  0.3 s. Keyboard: hold W/S, A/D, Q/E. Gamepad: hold LB or RB, left stick moves, right stick rotates.
- **Drive / Crab / Spin** presets, and a speed slider. Top speed is 0.3 m/s.
- The camera of the AGV and a mini map are shown; the **E-STOP** button is on the screen.
- Press **Release control** when done. If the PC or the network fails while you drive, the AGV stops, and your
  control ends after 10 s, so you can take it again from a restarted PC.

## 7. When something goes wrong

Look at the alarm first: it names the cause and a fix (Diagnostics → Fault library has every code). Then:

| Situation | What you see | What to do |
|---|---|---|
| Someone pressed an E-stop button or a bumper was hit | red **E-stop** / **Fault**, alarm ESTOP-A, ESTOP-B or BUMPER | make the area safe; release the button. An **engineer** clears faults (or releases the soft E-stop), then **Enable motion**, then **Resume** (or start the mission again) |
| Soft E-stop (yours, Esc or STOP ALL) | red **E-stop**, ESTOP-SOFT | an engineer presses **Release E-stop** and confirms; then **Enable motion**, then **Resume** |
| AGV waits at a crossing or aisle for a long time | Running, waiting; often another AGV is in the zone, or an AGV is offline | wait: an AGV only enters a zone it can confirm is free. If an AGV is offline or broken down in a zone, call an engineer |
| AGV blocked behind a stopped AGV | alarm TRAFFIC-BLOCKED after 60 s | it takes another way if the route graph has one; otherwise clear the blockage |
| Person or object in front | slows, then stops; alarm DETECTION-STOP | it continues by itself once the way is clear |
| AGV offline / stale (grey) | no fresh data | it keeps running its mission. Check its Wi-Fi; in the aisle, watch it physically |
| Arduino link lost / Pi rebooted | **Fault**, alarm ARDUINO-LINK or HEARTBEAT-LOST | the AGV has stopped and will not move by itself. Engineer: **Clear faults**, **Enable motion**, then **Resume** (after a Pi reboot: start the mission again) |
| Battery low | amber battery, BATTERY-LOW | let it charge (missions with a rule do this by themselves) |
| Docking or charging failed | DOCK-FAILED / CHARGE-FAILED | check the dock is clear and the contacts; call an engineer |
| "No connection to the backend" banner | values stale | AGVs keep running; tell the engineer / IT. Use hardware E-stops for anything urgent |

Never move an AGV by hand while it is powered and in Running state. Press its E-stop first.

## 8. Looking back: Replay

Replay plays back what happened in a time window, including the time the PC was off (the AGVs record it and upload
it when they are back online). Pick **Last 15 min … 24 hours** or a from/to time, **Load**, then play (1× to 300×)
or drag the time slider. The side panel shows each AGV's state, speed, battery and mission step at that moment and
the events of the last two minutes; click an event to jump to it.

## 9. End of shift

- Leave AGVs on their missions or **Cancel** them where they are; park them at a charger if the site requires it.
- Acknowledge or hand over open alarms.
- Sign out (top right). The AGVs do not need the PC overnight.
