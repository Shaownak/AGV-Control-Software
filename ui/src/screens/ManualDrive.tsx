import { Gamepad2, Hand, Keyboard, Lock, LockOpen, OctagonX, Video } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { useAuth } from "../api/auth";
import { ApiError } from "../api/client";
import { acquireControl, releaseControl } from "../api/queries";
import { TeleopSocket, type TeleopState } from "../api/teleop";
import { isStale, useTelemetry } from "../api/telemetry";
import { StatusBadge } from "../components/StatusBadge";
import { CameraPanel } from "../components/CameraPanel";
import { Button } from "../components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card";
import { Slider } from "../components/ui/slider";
import { Joystick } from "../drive/Joystick";
import { readGamepad, useKeyboardDrive } from "../drive/inputs";
import { NO_INPUT, pickInput, toCommand, type DriveInput, type Preset } from "../drive/teleopMath";
import { runCommand, useNow } from "../hooks";
import { LIMITS } from "../lib/config";
import { cn } from "../lib/utils";
import { FleetMap } from "../map/FleetMap";
import { statusLook } from "../status";
import { toast, useUi } from "../store";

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

export function ManualDrive() {
  const { selected, select } = useUi();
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
      const screen: DriveInput = stick.current || rotateStick.current !== null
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

  return (
    <div className="grid h-full min-h-0 grid-cols-[1fr_22rem] gap-3 p-3">
      <div className="flex min-h-0 flex-col gap-3">
        <Card className="relative flex min-h-0 grow flex-col justify-center p-3">
          {agv ? (
            <CameraPanel agvId={agv.agv_id} cameras={agv.info?.cameras ?? []} online={agv.online} />
          ) : (
            <div className="flex flex-col items-center text-muted">
              <Video className="h-10 w-10" aria-hidden />
              <span className="mt-2 text-sm">Pick the AGV to drive to see its cameras.</span>
            </div>
          )}
          <FleetMap className="absolute bottom-3 right-3 h-48 w-72 shadow-lg" />
        </Card>
        <Card>
          <CardContent className="flex items-center justify-around gap-6">
            <div className="flex flex-col items-center gap-2">
              <Joystick label="Translate (hold to drive)" onChange={(val) => (stick.current = val)} size={210} />
              <span className="text-xs text-muted">Move: hold and drag</span>
            </div>
            <div className="flex flex-col items-center gap-3">
              <div className="flex gap-1" role="group" aria-label="Drive preset">
                {PRESETS.map((p) => (
                  <Button key={p.id} size="sm" variant={preset === p.id ? "primary" : "default"} onClick={() => setPreset(p.id)} aria-pressed={preset === p.id}>
                    {p.label}
                  </Button>
                ))}
              </div>
              <div className="w-56">
                <div className="mb-1 flex justify-between text-sm">
                  <span className="text-muted">Speed</span>
                  <span className="font-mono">{((speedPct / 100) * LIMITS.manualMaxSpeedMs).toFixed(2)} m/s max</span>
                </div>
                <Slider label="Manual speed" value={speedPct} min={10} max={100} step={10} onChange={setSpeedPct} />
              </div>
              <div
                className={cn(
                  "flex items-center gap-2 rounded-md px-3 py-2 text-sm font-semibold",
                  driving ? "bg-st-running/20 text-st-running" : "bg-panel-2 text-muted",
                )}
                aria-live="polite"
              >
                <Hand className="h-4 w-4" aria-hidden />
                {driving ? `Dead-man held (${active.source})` : "Dead-man released: AGV stopped"}
              </div>
            </div>
            <div className="flex flex-col items-center gap-2">
              <Joystick label="Rotate (hold to turn)" axis="x" onChange={(val) => (rotateStick.current = val ? val.left : null)} size={210} />
              <span className="text-xs text-muted">Rotate: hold and drag left/right</span>
            </div>
          </CardContent>
        </Card>
      </div>

      <div className="flex min-h-0 flex-col gap-3 overflow-y-auto">
        <Card>
          <CardHeader>
            <CardTitle>AGV</CardTitle>
            <StatusBadge look={look} />
          </CardHeader>
          <CardContent className="space-y-3">
            <select
              className="h-10 w-full rounded-md border border-border bg-panel-2 px-2"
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
            <div className="flex justify-between text-sm">
              <span className="text-muted">Speed</span>
              <span className="font-mono">{speed.toFixed(2)} m/s</span>
            </div>
            {session ? (
              <Button className="w-full" onClick={() => void stop(session)}>
                <LockOpen className="h-4 w-4" aria-hidden /> Release control
              </Button>
            ) : (
              <Button className="w-full" variant="primary" disabled={!agv?.online || stale} onClick={() => void take()}>
                <Lock className="h-4 w-4" aria-hidden /> Take control
              </Button>
            )}
            {session && link !== "open" && <p className="text-sm text-st-warning">Drive link: {link}</p>}
            {stale && agv && <p className="text-sm text-st-offline">No live data from this AGV.</p>}
            <Button
              className="w-full"
              size="lg"
              variant="danger"
              disabled={!agv?.online}
              onClick={() => agv && void runCommand({ agvId: agv.agv_id, command: "soft_estop" }, `${agv.name}: soft E-stop latched`)}
            >
              <OctagonX className="h-5 w-5" aria-hidden /> E-STOP
            </Button>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Controls</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-sm text-muted">
            <p className="flex items-center gap-2">
              <Keyboard className="h-4 w-4" aria-hidden /> W/S forward/back, A/D crab, Q/E rotate (hold).
            </p>
            <p className="flex items-center gap-2">
              <Gamepad2 className={cn("h-4 w-4", gamepad && "text-st-running")} aria-hidden />
              {gamepad ? "Gamepad connected: hold LB or RB, left stick moves, right stick rotates." : "No gamepad detected."}
            </p>
            <p>Top speed is limited to {LIMITS.manualMaxSpeedMs} m/s. Releasing the stick, keys or LB/RB stops the AGV within 300 ms.</p>
            <p>Esc = E-stop the selected AGV.</p>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
