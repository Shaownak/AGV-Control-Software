// Manual Drive cockpit (UI.8): the camera feed edge to edge (or a 3D chase view when there is no picture) under a
// translucent HUD: speed arc, heading tape, wheel angles with the preset preview, obstacle proximity from LiDAR and
// sonar, mini-map, dead-man indicator and gamepad status. The control logic is unchanged from P1.6: control lock,
// 20 Hz teleop, nothing sent without a held dead-man, the AGV stops 300 ms after the last message. STOP ALL stays
// in the command bar above the cockpit; Exit is always visible.
import { Box, Factory, Gamepad2, Keyboard, Lock, LockOpen, LogOut, OctagonX, Power, Video } from "lucide-react";
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";

import { useAuth } from "../api/auth";
import { ApiError } from "../api/client";
import { acquireControl, releaseControl } from "../api/queries";
import { TeleopSocket, type TeleopState } from "../api/teleop";
import { isStale, useTelemetry } from "../api/telemetry";
import { CameraFeed } from "../components/CameraPanel";
import { StatusBadge } from "../components/StatusBadge";
import { Button } from "../components/ui/button";
import { Slider } from "../components/ui/slider";
import { ArcGauge, BatteryRing, SignalBars } from "../design-system/DataViz";
import { Kbd } from "../design-system/Field";
import { DeadmanPill, HeadingTape, ProximityRadar, proximitySectors, WheelIndicator } from "../drive/Hud";
import { Joystick } from "../drive/Joystick";
import { readGamepad, useKeyboardDrive } from "../drive/inputs";
import { NO_INPUT, pickInput, toCommand, type DriveInput, type Preset } from "../drive/teleopMath";
import { runCommand, useNow } from "../hooks";
import { LIMITS } from "../lib/config";
import { cn } from "../lib/utils";
import { FleetMap } from "../map/FleetMap";
import { statusLook } from "../status";
import { usePrefs } from "../prefs";
import { toast, useUi } from "../store";
import { webglAvailable } from "../three/quality";
import { useViewport } from "../lib/useViewport";

const ChaseView = lazy(() => import("../three/ChaseView").then((m) => ({ default: m.ChaseView })));

const LOOP_MS = 1000 / LIMITS.teleopHz;
const PRESETS: { id: Preset; label: string }[] = [
  { id: "normal", label: "Drive" },
  { id: "crab", label: "Crab" },
  { id: "spin", label: "Spin" },
];

interface Session {
  agvId: number;
  sessionId: string;
}

function hud(className?: string) {
  return cn("rounded-xl border border-white/10 bg-[#0a0a0a]/80 backdrop-blur-sm", className);
}

function Proximity({ agvId, size }: { agvId: number; size: number }) {
  const scan = useTelemetry((s) => s.scans[agvId]);
  const sonar = useTelemetry((s) => s.sonars[agvId]);
  return <ProximityRadar sectors={proximitySectors(scan, sonar)} size={size} />;
}

export function ManualDrive() {
  const { selected, select, setScreen, setExtraStreams } = useUi();
  const agvs = useTelemetry((s) => s.agvs);
  const config = useTelemetry((s) => s.config);
  const token = useAuth((s) => s.token);
  const now = useNow(250);

  const [session, setSession] = useState<Session | null>(null);
  const [link, setLink] = useState<TeleopState>("closed");
  const [preset, setPreset] = useState<Preset>("normal");
  const [speedPct, setSpeedPct] = useState(50);
  const [active, setActive] = useState<{ source: string; deadman: boolean }>({ source: "", deadman: false });
  const [gamepad, setGamepad] = useState(false);
  const [view, setView] = useState<"camera" | "3d">("camera");
  // Compact HUD on laptop screens: smaller instruments, no help texts, icon-only switches.
  const vp = useViewport();
  const compact = vp.w < 1600 || vp.h < 860;
  const floorStyle = usePrefs((s) => s.floorStyle);
  const setFloorStyle = usePrefs((s) => s.setFloorStyle);

  const socket = useRef<TeleopSocket | null>(null);
  const stick = useRef<{ forward: number; left: number } | null>(null);
  const rotateStick = useRef<number | null>(null);
  const settings = useRef({ preset, speedPct });
  useEffect(() => {
    settings.current = { preset, speedPct };
  }, [preset, speedPct]);
  const readKeys = useKeyboardDrive(session !== null);

  const agv = selected != null ? agvs[selected] : undefined;
  const stale = isStale(agv, config, now);
  const list = Object.values(agvs).sort((a, b) => a.agv_id - b.agv_id);

  // LiDAR and sonar of the driven AGV for the proximity radar.
  useEffect(() => {
    setExtraStreams(selected != null ? [`scan:${selected}`, `sonar:${selected}`] : []);
    return () => setExtraStreams([]);
  }, [selected, setExtraStreams]);

  const stop = useCallback(async (s: Session | null) => {
    socket.current?.close();
    socket.current = null;
    setLink("closed");
    setSession(null);
    if (s) {
      try {
        await releaseControl(s.agvId);
      } catch {
        /* AGV may already have dropped control (E-stop, offline) */
      }
    }
  }, []);

  const take = async () => {
    if (selected == null || !token) return;
    try {
      const out = await acquireControl(selected);
      const s = { agvId: selected, sessionId: out.session_id };
      const ws = new TeleopSocket(
        selected,
        out.session_id,
        token,
        (st, reason) => {
          setLink(st);
          if (st === "rejected") toast.error(`Manual control ended: ${reason || "rejected"}`);
        },
        (state) => {
          toast.error(`AGV left manual mode (${state}). Control released.`);
          void stop(s);
        },
      );
      ws.open();
      socket.current = ws;
      setSession(s);
    } catch (err) {
      toast.error(`Cannot take control: ${err instanceof ApiError ? err.detail : String(err)}`);
    }
  };

  // 20 Hz send loop. Nothing is sent without a held dead-man; the AGV stops 300 ms after the last message.
  useEffect(() => {
    if (!session) return;
    const t = setInterval(() => {
      // Another AGV was selected (list or mini-map): release control of this one.
      if (useUi.getState().selected !== session.agvId) {
        void stop(session);
        return;
      }
      const pad = readGamepad();
      setGamepad(pad.connected);
      const screen: DriveInput =
        stick.current || rotateStick.current !== null
          ? { forward: stick.current?.forward ?? 0, left: stick.current?.left ?? 0, rotate: rotateStick.current ?? 0, deadman: true }
          : NO_INPUT;
      const keys = readKeys();
      const input = pickInput(screen, pad.input, keys);
      const source = input === screen && screen.deadman ? "screen" : input === pad.input && pad.input.deadman ? "gamepad" : keys.deadman ? "keyboard" : "";
      setActive((prev) => (prev.source === source && prev.deadman === input.deadman ? prev : { source, deadman: input.deadman }));
      socket.current?.send(toCommand(input, settings.current.preset, settings.current.speedPct / 100));
    }, LOOP_MS);
    return () => clearInterval(t);
  }, [session, readKeys, stop]);

  // Gamepad presence also while not driving (status indicator).
  useEffect(() => {
    if (session) return;
    const t = setInterval(() => setGamepad(readGamepad().connected), 1000);
    return () => clearInterval(t);
  }, [session]);

  // Leaving the screen releases control (ref, so the cleanup runs on unmount only).
  const sessionRef = useRef<Session | null>(null);
  useEffect(() => {
    sessionRef.current = session;
  }, [session]);
  useEffect(() => () => void stop(sessionRef.current), [stop]);

  const look = statusLook(agv?.status?.state, agv?.online ?? false, stale);
  const v = agv?.status?.velocity;
  const speed = v ? Math.hypot(v.vx ?? 0, v.vy ?? 0) : 0;
  const driving = session !== null && link === "open" && active.deadman;
  // Motion stays disabled after an E-stop release until someone enables it deliberately (never auto-resumes);
  // until then the AGV ignores the drive input, so the cockpit says why and offers the switch.
  const st = agv?.status;
  const motionOff = !!agv?.online && st?.motion_enabled === false && !st.estop_latched && st.state !== "ESTOP" && st.state !== "FAULT";
  const cameras = agv?.info?.cameras ?? [];
  const gl = webglAvailable();
  const showCamera = view === "camera" && cameras.length > 0 && !!agv?.online;

  return (
    <div className="dark relative h-full overflow-hidden bg-[#03060a] text-white" data-testid="cockpit">
      {/* Backdrop: camera edge to edge, or the 3D chase view */}
      <div className="absolute inset-0">
        {agv && showCamera && cameras[0] ? (
          <CameraFeed
            key={`${agv.agv_id}:${cameras[0]}`}
            agvId={agv.agv_id}
            camera={cameras[0]}
            className="h-full rounded-none"
            cinematic
            onError={(m) => {
              setView("3d");
              toast.info(`Camera unavailable (${m}): showing the 3D chase view.`);
            }}
          />
        ) : agv && gl ? (
          <Suspense fallback={<div className="h-full w-full bg-[#03060a]" />}>
            <ChaseView agvId={agv.agv_id} className="h-full w-full" />
          </Suspense>
        ) : (
          <div className="flex h-full flex-col items-center justify-center text-white/60">
            <Video className="h-10 w-10" aria-hidden />
            <span className="mt-2 text-sm">Pick the AGV to drive to see its cameras.</span>
          </div>
        )}
        <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_center,transparent_45%,rgb(0_0_0/0.65))]" aria-hidden />
      </div>

      {/* Top row */}
      <div className="absolute inset-x-0 top-0 flex items-start justify-between gap-4 p-4">
        <div className={hud("flex items-center gap-3 p-3")}>
          <select
            className="h-10 rounded-md border px-2 text-sm"
            value={selected ?? ""}
            onChange={(e) => select(e.target.value ? Number(e.target.value) : null)}
            aria-label="AGV to drive"
          >
            <option value="">Choose an AGV…</option>
            {list.map((a) => (
              <option key={a.agv_id} value={a.agv_id}>
                {a.name}
              </option>
            ))}
          </select>
          {agv && (
            <>
              <StatusBadge look={look} />
              <SignalBars rssi={agv.status?.link?.rssi_dbm} wired={agv.status?.link?.type === "wired"} online={agv.online} />
              <BatteryRing pct={agv.status?.battery?.pct} charging={agv.status?.battery?.charging ?? false} size={40} />
            </>
          )}
          {session ? (
            <Button onClick={() => void stop(session)}>
              <LockOpen className="h-4 w-4" aria-hidden /> Release control
            </Button>
          ) : (
            <Button variant="primary" disabled={!agv?.online || stale} onClick={() => void take()}>
              <Lock className="h-4 w-4" aria-hidden /> Take control
            </Button>
          )}
        </div>

        <div className="flex flex-col items-center gap-2">
          {agv && (
            <div className={hud("px-4 pb-2 pt-1")}>
              <HeadingTape thetaRad={agv.status?.pose?.theta} />
            </div>
          )}
          <DeadmanPill held={driving} source={active.source} active={session !== null} motionOff={motionOff} />
          {motionOff && (
            <div className={hud("flex items-center gap-3 py-1.5 pl-3 pr-1.5")} data-testid="motion-off">
              <span className="whitespace-nowrap text-sm text-white/85">Motion is off (it stays off after an E-stop release).</span>
              <Button
                size="sm"
                variant="primary"
                onClick={() => void runCommand({ agvId: agv.agv_id, command: "enable_motion" }, `${agv.name}: motion enabled`)}
              >
                <Power className="h-4 w-4" aria-hidden /> Enable motion
              </Button>
            </div>
          )}
          {session && link !== "open" && <p className="rounded-md bg-[#f59e0b]/20 px-2 py-1 text-sm text-[#fcd34d]">Drive link: {link}</p>}
          {stale && agv && <p className="rounded-md bg-black/50 px-2 py-1 text-sm text-white/80">No live data from this AGV.</p>}
        </div>

        <div className="flex items-center gap-2">
          <div className={hud("flex items-center gap-1 p-1")} role="group" aria-label="Backdrop">
            <Button size="sm" variant="toggle" onClick={() => setView("camera")} aria-pressed={view === "camera"} disabled={!cameras.length}>
              <Video className="h-4 w-4" aria-hidden /> <span className={compact ? "sr-only" : undefined}>Camera</span>
            </Button>
            <Button size="sm" variant="toggle" onClick={() => setView("3d")} aria-pressed={view === "3d"} disabled={!gl}>
              <Box className="h-4 w-4" aria-hidden /> <span className={compact ? "sr-only" : undefined}>3D</span>
            </Button>
            <span className="mx-0.5 h-5 w-px bg-white/15" aria-hidden />
            <Button
              size="sm"
              variant="toggle"
              onClick={() => setFloorStyle(floorStyle === "factory" ? "schematic" : "factory")}
              aria-pressed={floorStyle === "factory"}
              disabled={!gl || showCamera}
              title="Realistic factory floor in the 3D view (synthetic when there is no floor map)"
            >
              <Factory className="h-4 w-4" aria-hidden /> <span className={compact ? "sr-only" : undefined}>Factory</span>
            </Button>
          </div>
          <span
            className={hud("flex h-11 w-11 items-center justify-center")}
            title={gamepad ? "Gamepad connected: hold LB or RB to drive" : "No gamepad detected"}
            role="img"
            aria-label={gamepad ? "Gamepad connected" : "No gamepad"}
          >
            <Gamepad2 className={cn("h-[18px] w-[18px]", gamepad ? "text-[#4ade80]" : "text-white/45")} aria-hidden />
          </span>
          <Button onClick={() => setScreen("fleet")} aria-label="Exit cockpit" className="border-white/20 bg-black/55 text-white hover:bg-black/75">
            <LogOut className="h-4 w-4" aria-hidden /> <span className={compact ? "sr-only" : undefined}>Exit</span>
          </Button>
        </div>
      </div>

      {/* Left: wheels + presets + speed */}
      <div className={hud(cn("absolute left-4 flex -translate-y-1/2 flex-col items-center gap-3", compact ? "top-[45%] w-48 p-3" : "top-1/2 w-60 p-4"))}>
        <div className="text-xs font-medium text-white/60">Wheels</div>
        <WheelIndicator steeringRad={agv?.status?.steering_rad} preset={preset} />
        <div className="flex gap-1" role="group" aria-label="Drive preset">
          {PRESETS.map((p) => (
            <Button key={p.id} size="sm" variant="toggle" onClick={() => setPreset(p.id)} aria-pressed={preset === p.id}>
              {p.label}
            </Button>
          ))}
        </div>
        <div className="w-full">
          <div className="mb-1 flex justify-between text-sm">
            <span className="text-white/70">Speed</span>
            <span className="font-mono">{((speedPct / 100) * LIMITS.manualMaxSpeedMs).toFixed(2)} m/s max</span>
          </div>
          <Slider label="Manual speed" value={speedPct} min={10} max={100} step={10} onChange={setSpeedPct} />
        </div>
      </div>

      {/* Right: proximity */}
      {agv && (
        <div className={hud(cn("absolute right-4 flex -translate-y-1/2 flex-col items-center gap-2", compact ? "top-[45%] p-3" : "top-1/2 p-4"))}>
          <div className="text-xs font-medium text-white/60">Proximity</div>
          <Proximity agvId={agv.agv_id} size={compact ? 124 : 170} />
        </div>
      )}

      {/* Bottom: mini-map, sticks + speed arc, E-STOP */}
      <div className="absolute inset-x-0 bottom-0 flex items-end justify-between gap-4 p-4">
        <FleetMap className={cn("shrink-0 shadow-lg", compact ? "h-28 w-44" : "h-44 w-64")} toolbar={false} />
        <div className="flex items-end gap-6">
          <div className="flex flex-col items-center gap-1">
            <Joystick label="Translate (hold to drive)" onChange={(val) => (stick.current = val)} size={compact ? 132 : 180} />
            {!compact && <span className="text-xs text-white/70">Move: hold and drag</span>}
          </div>
          <div className={hud("flex flex-col items-center px-5 pb-3 pt-2")}>
            <ArcGauge value={speed} max={LIMITS.manualMaxSpeedMs} limit={(speedPct / 100) * LIMITS.manualMaxSpeedMs} unit="m/s" label="Speed" size={compact ? 140 : 190} />
            <div className={cn("flex items-center gap-1.5 text-xs text-white/70", compact && "hidden")}>
              <Keyboard className="h-3.5 w-3.5" aria-hidden /> <Kbd>W</Kbd>
              <Kbd>A</Kbd>
              <Kbd>S</Kbd>
              <Kbd>D</Kbd> move · <Kbd>Q</Kbd>
              <Kbd>E</Kbd> rotate
            </div>
          </div>
          <div className="flex flex-col items-center gap-1">
            <Joystick label="Rotate (hold to turn)" axis="x" onChange={(val) => (rotateStick.current = val ? val.left : null)} size={compact ? 132 : 180} />
            {!compact && <span className="text-xs text-white/70">Rotate: hold and drag left/right</span>}
          </div>
        </div>
        <div className="flex flex-col items-end gap-2">
          <p className={cn("max-w-56 text-right text-xs text-white/70", compact && "hidden")}>
            Top speed {LIMITS.manualMaxSpeedMs} m/s. Releasing the stick, keys or LB/RB stops the AGV within 300 ms. Esc = E-stop.
          </p>
          <Button
            size="lg"
            variant="dangerSolid"
            className={compact ? "h-12 px-5 text-base font-semibold tracking-[0.06em]" : "h-16 px-8 text-lg font-semibold tracking-[0.06em]"}
            disabled={!agv?.online}
            onClick={() => agv && void runCommand({ agvId: agv.agv_id, command: "soft_estop" }, `${agv.name}: soft E-stop latched`)}
          >
            <OctagonX className="h-6 w-6" aria-hidden /> E-STOP
          </Button>
        </div>
      </div>
    </div>
  );
}
