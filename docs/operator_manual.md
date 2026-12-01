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

## 2. Starting and signing in

Start **Fleet Control Station** from the Start menu. A short start-up screen shows what the station is doing:
starting services, connecting to the fleet network, discovering AGVs (with the number found) and loading maps. It
ticks each step as it really finishes (2-4 s on a normal start); click or press any key to skip it. It never hides a
critical alarm: if one is active, the start-up screen closes at once.

Sign in with your user name and password. Your admin creates users in Settings > Users & Roles.

![Sign-in](images/ui/login.png)

| Role | May |
|---|---|
| Operator | watch, acknowledge alarms, pause / resume / E-stop / STOP ALL, set speed limits, start / cancel missions, send signals, drive by hand |
| Engineer | everything an operator may, plus: release E-stops, clear faults, home steering, maps and routes, edit and publish missions, detection rules, roster, tuning and calibration, self-test |
| Admin | everything, plus users, backups, rebooting AGVs, alarm sound volume |

Buttons you may not use are greyed out; hovering them says which role is needed. Every command and every AGV
state change is written to the audit log with your name and the time.

## 3. The screen

- **Title bar (very top):** product, site, and the connection pill (green "Live · 9/10 AGVs" = connected to the
  backend; red "Backend offline" = not). Minimise / maximise / close on the right.
- **Command bar:** the screen name, **search and commands** (click it or press **Ctrl+K**: type an AGV name, a
  screen or an action such as "pause" or "stop all", then Enter), the **alarm bell** with the number of active alarms
  (click for the list), light / dark theme, full screen (kiosk), your user menu (theme, reduce motion, sign out) and
  **STOP ALL**.
- **STOP ALL** is always visible on every screen, above every dialog and panel. It sends at once, with no
  confirmation; the animation comes after the command has gone out.
- **Banners under the command bar** (they stay until the situation is resolved):
  - red, pulsing **CRITICAL ALARM** with **Acknowledge**: a critical alarm (e.g. a pressed E-stop button). Its sound
    repeats until someone acknowledges it;
  - dark red **E-stop latched on AGV-xx**: click the AGV name to open it. An engineer releases the E-stop from the
    AGV panel; the AGV never resumes by itself;
  - amber **No connection to the backend**: values may be old and commands may not get through. The AGVs keep
    running. Use hardware E-stops if needed.
- **Left rail:** Fleet, AGV (detail of the selected AGV), Manual, Map Studio, Missions, Tuning, Diagnostics, Replay,
  Settings. The arrow at the bottom shows the labels.
- Messages ("toasts") appear at the top right of the content area and disappear after a few seconds.

### Status colours (always with an icon and a word)

| Colour | States |
|---|---|
| Green | Running (mission), Manual |
| Blue | Idle, Booting, Homing |
| Amber | Paused, Charging |
| Red | E-stop, Fault (red glow on the map and in 3D) |
| Grey | Offline; "(stale)" when no fresh data arrived for more than 1 s |

A **stale** AGV shows "Last data … ago" on its card. Treat its position and state as unknown until it is fresh
again.

## 4. Fleet screen

![Fleet screen, dark theme](images/ui/fleet-dark.png)

- **Figures (top):** AGVs online, running, charging, in fault or E-stop, missions completed today and fleet uptime
  since this station started, with small trend lines.
- **AGV cards (left):** name, status, battery ring with percentage (and "x min" left or "full in x min" once the
  station has seen the trend), signal bars and link, current mission with a progress bar. Search by name and filter
  All / Running / Attention / Offline. Click a card to select the AGV; double-click opens its detail screen.
- **Map (centre)**, two views:
  - **2D**: the floor plan with walls, the route lanes, the AGVs with heading and a coloured ring (pulsing red for
    E-stop / fault), planned paths and the LiDAR of the selected AGV (toolbar buttons). Click an AGV to select it;
    drag to pan, scroll to zoom.
  - **3D**: the same floor as a 3D model (the "digital twin"): lanes glow with arrows in the driving direction,
    stations / chargers / docks are labelled pads, lock zones are see-through boxes that turn amber while an AGV
    is inside, and a lane two AGVs share for passing glows amber. Each AGV shows its state colour, its planned path
    and a label (name, battery, task). Click an AGV: the view flies to it. Double-click (or **Follow**): the camera
    follows it. Drag to orbit, right-drag to pan, scroll to zoom, the target button resets the view.
- **Side panel (right)** for the selected AGV:
  - speed gauge (the amber mark is its speed limit), mode, motion, speed limit, position, localization, lane / node;
  - **Pause / Resume**, **E-stop**, **Go to charger** (nearest charger of its route graph), **Manual drive**,
    **Enable / Disable motion**, **Release E-stop** (engineer, asks to confirm);
  - **Clear faults** and **Home steering** (engineer) while the AGV is in Fault, E-stop or Homing;
  - **Speed limit** slider (it can only lower the AGV's configured maximum);
  - the live **cameras** (pick front or rear; the eye button shows detections).
- **Alarms and events (bottom, collapsible):** active alarms with a severity colour, time, AGV and suggested fix.
  **Acknowledge** to show you have seen it; the alarm stays until its cause is gone. The Events tab lists state
  changes and commands.

![3D fleet view](images/ui/fleet-3d.png)

### AGV detail

AGV in the rail (or double-click a card, or Ctrl+K and the AGV name). At the top: the live 3D model of the AGV (its
wheels steer and turn as the real ones do; drag to rotate; a faulty part glows red), state, battery, link and quick
actions. Tabs: **Overview** (identity, position, mission steps, alarms), **Cameras** (both cameras side by side with
detection boxes; the corner button shows one full screen), **Telemetry** (live charts: speed, steering, battery,
localization), **Parameters**, **Diagnostics** and **Logs**.

![AGV detail](images/ui/agv-detail.png)

### Keyboard shortcuts

| Key | Does |
|---|---|
| Ctrl+K | search and commands |
| Space | pause / resume the selected AGV |
| Esc | soft E-stop the selected AGV (latched) |
| W / S, A / D, Q / E | manual drive (Manual screen, while you hold control) |

Shortcuts do nothing while you type in a field or while a dialog or the search is open.

### Factory view (2D, 3D and Manual Drive)

The **Factory** button in the map toolbar (and next to Camera / 3D in Manual Drive) shows the floor as a real hall:
concrete with expansion joints, painted lane markings (yellow edges, white arrows on one-way lanes, dashed centre lines
on two-way lanes), station / charger / dock boxes, racking, walls and columns. With a floor map, its walls and
obstacles become building walls and racks. Without a floor map a **synthetic plant** is shown around the route graph,
marked "No floor map yet: synthetic factory layout": loading docks, a glass office, a green pedestrian walkway with
zebra crossings, production cells (machines, assembly benches, robot cells, conveyors) inside the AGV loop and storage
around it. Nothing in it ever stands on an AGV lane. Press **Factory** again for the plain schematic map. Map Studio
always shows the plain map for editing.

### Smaller screens

On laptop-size windows (narrower than about 1536 px) the left rail shows icons only (hover for the name; the button at
the bottom opens the labels for the session), side panels are narrower, map toolbar buttons show icons only, the
alarm drawer is shorter and the Manual Drive cockpit uses compact instruments. STOP ALL is always fully visible.

## 5. Missions

A mission is a list of steps (go to a station, wait, wait for a signal, dock, charge, loop) that an AGV stores and
runs **on its own**. Engineers build and publish missions; operators run them.

**Start a mission:** Missions screen → pick the mission on the left → in **Run**, press **Start <mission>** on the
AGV. Start is only offered when the AGV is online and has that mission stored ("<mission> on this AGV: v3").
"not stored" means an engineer must publish it first; "older than the PC" means the AGV has an older version.

**While it runs:** the AGV's line shows "mission · step n/m · state" (running, waiting, paused, …), the same as its
card on the Fleet screen. In the step timeline the step an AGV is on glows and shows "AGV-xx here". Engineers
reorder steps by dragging the handle on the left of a step (or with the arrow buttons).

![Missions](images/ui/missions.png)

| To | Do |
|---|---|
| hold the AGV briefly | **Pause** (Run panel, side panel or Space). It stops where it is |
| continue | **Resume** |
| end the mission | **Cancel**. The AGV becomes Idle where it is |
| release a "wait for signal" step | type the signal name in **Signal** and press the send button (all online AGVs get it) |

Low battery: missions with a charging rule go to a charger by themselves. Without a mission, an idle AGV below
25 % goes charging on its own after a quiet minute. Below 10 % new missions are refused.

## 6. Driving by hand

Manual in the rail → pick the AGV (top left) → **Take control**. Only one person can control an AGV at a time; the
AGV must be Idle or Paused. The screen is a cockpit: the AGV's front camera fills the screen (when there is no
picture, a 3D view from behind the AGV is shown instead; switch with **Camera / 3D** at the top right).

![Manual drive cockpit](images/ui/manual-drive.png)

- Hold the left joystick (drive) or the right one (rotate). Releasing it is the dead-man: the AGV stops within
  0.3 s. Keyboard: hold W/S, A/D, Q/E. Gamepad: hold LB or RB, left stick moves, right stick rotates. The pill under
  the heading says whether the dead-man is held and by what; "Gamepad" at the top right shows a connected gamepad.
- **Drive / Crab / Spin** presets (the wheel indicator on the left shows the wheels' live angle and, dashed, the
  preset), and a speed slider. Top speed is 0.3 m/s.
- On the instruments: speed (amber mark = your speed setting), heading, battery, and **Proximity** on the right:
  sectors around the AGV turn amber below 1.5 m and red below 0.6 m (from the LiDAR and the sonars).
- The mini map is at the bottom left, the **E-STOP** button at the bottom right, **Exit** at the top right, and
  STOP ALL stays in the command bar.
- Press **Release control** when done (Exit and leaving the screen release it too). If the PC or the network fails
  while you drive, the AGV stops, and your control ends after 10 s, so you can take it again from a restarted PC.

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

## 10. Appearance, sound and 3D quality (Settings)

These settings belong to this PC (each station keeps its own).

**Appearance & Branding:** dark theme (matte black, for control rooms; the default) or light theme (bright factory
floor), with a live preview; the accent colour (Graphite by default, or Signal blue, Teal, Copper; unless the site's
branding fixes it); **Reduce motion**, which turns off
non-essential animation and the 3D idle animation (the Windows "reduce animations" setting is honoured as well).
Alarms and E-stop indications stay visible in every case. The product name, logo and colours come from the site's
branding.

![Appearance settings, light theme](images/ui/settings-appearance-light.png)

**Sound:** a master volume and three groups, each with sample buttons:

| Group | Sounds | Who can change it |
|---|---|---|
| Interface | soft click on buttons and switches, panel, start-up, sign-in, command sent / confirmed | anyone; can be muted |
| Notifications | mission started / done, AGV connected / lost, warning | anyone; can be muted |
| Alarms | critical alarm (repeats until acknowledged), E-stop, STOP ALL | admin only; can be lowered to 35 % but never muted |

![Sound settings](images/ui/settings-sound.png)

**Quality / Performance** (3D views): **Auto** (chosen from this PC's graphics on first run), **High** (shadows,
glow, anti-aliasing, particles), **Balanced** (the default on laptops: lighter shadows and glow, 60 fps on built-in
graphics) and **Performance** (no shadows, glow or particles: old PCs, remote desktop). The card "In effect" shows
what is on. Without 3D support the Fleet screen shows the 2D map and the 3D button is disabled.

![Quality settings](images/ui/settings-quality.png)

