// AGV Detail (UI.7): a hero header with the live 3D mirror of the AGV (steering and wheels from telemetry,
// rotatable), state, battery and link, then tabs: Overview, Cameras, Telemetry, Parameters, Diagnostics, Logs.
import { Activity, ArrowLeft, Bot, Camera, Cpu, Gamepad2, Gauge, ListTree, MapPin, OctagonX, Pause, Play, ScrollText, SlidersHorizontal } from "lucide-react";
import { motion } from "motion/react";
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import type uPlot from "uplot";

import { useCan } from "../api/permissions";
import { isStale, useAgvRoster, useTelemetry } from "../api/telemetry";
import { CameraFeed } from "../components/CameraPanel";
import { Button } from "../components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card";
import { BatteryRing, NumberTicker, SignalBars } from "../design-system/DataViz";
import { LiveChart, type ChartSeries } from "../design-system/LiveChart";
import { Skeleton } from "../design-system/Skeleton";
import { EmptyState } from "../design-system/State";
import { StatusChip } from "../design-system/StatusChip";
import { Tabs } from "../design-system/Tabs";
import { MOTION } from "../design-system/tokens";
import { runCommand, useNow } from "../hooks";
import { webglAvailable } from "../three/quality";
import { firstHotspot, HOTSPOT_LABEL } from "../three/hotspots";
import { statusLook } from "../status";
import { useUi } from "../store";
import { EventsTab, FaultsTab, HealthTab, LogsTab } from "./Diagnostics";
import { ParamsCard } from "./Tuning";

const AgvViewer = lazy(() => import("../three/AgvViewer").then((m) => ({ default: m.AgvViewer })));

type Tab = "overview" | "cameras" | "telemetry" | "params" | "diagnostics" | "logs";

const HISTORY_S = 60;
const SPEED_RANGE: [number, number] = [-0.5, 0.6];
const STEER_RANGE: [number, number] = [-90, 90];
const SAMPLE_MS = 100;

/** Rolling telemetry of one AGV for the charts (10 Hz, last 60 s). */
function useTelemetryHistory(agvId: number) {
  const buf = useRef<number[][]>([[], [], [], [], [], [], [], [], []]);
  useEffect(() => {
    buf.current = [[], [], [], [], [], [], [], [], []];
    const t0 = performance.now();
    const id = setInterval(() => {
      const st = useTelemetry.getState().agvs[agvId]?.status;
      const t = (performance.now() - t0) / 1000;
      const v = st?.velocity;
      const row = [
        t,
        v ? Math.hypot(v.vx ?? 0, v.vy ?? 0) : 0,
        v?.wz ?? 0,
        st?.battery?.pct ?? NaN,
        st?.battery?.voltage_v ?? NaN,
        st?.battery?.current_a ?? NaN,
        ((st?.steering_rad?.[0] ?? NaN) * 180) / Math.PI,
        ((st?.steering_rad?.[1] ?? st?.steering_rad?.[0] ?? NaN) * 180) / Math.PI,
        (st?.localization_score ?? NaN) * 100,
      ];
      const b = buf.current;
      row.forEach((val, i) => b[i]?.push(val));
      while ((b[0]?.length ?? 0) > (HISTORY_S * 1000) / SAMPLE_MS) for (const col of b) col.shift();
    }, SAMPLE_MS);
    return () => clearInterval(id);
  }, [agvId]);
  return (cols: number[]): uPlot.AlignedData => [buf.current[0] ?? [], ...cols.map((c) => buf.current[c] ?? [])] as uPlot.AlignedData;
}

function TelemetryTab({ agvId }: { agvId: number }) {
  const get = useTelemetryHistory(agvId);
  const speed = useMemo<ChartSeries[]>(() => [
    { label: "Speed", unit: "m/s", color: "#22d3ee", fill: true },
    { label: "Yaw rate", unit: "rad/s", color: "#7c8cff" },
  ], []);
  const battery = useMemo<ChartSeries[]>(() => [{ label: "Battery", unit: "%", color: "#22c55e", fill: true }], []);
  const power = useMemo<ChartSeries[]>(() => [
    { label: "Voltage", unit: "V", color: "#f59e0b" },
    { label: "Current", unit: "A", color: "#e879f9" },
  ], []);
  const steer = useMemo<ChartSeries[]>(() => [
    { label: "Left wheel", unit: "°", color: "#22d3ee" },
    { label: "Right wheel", unit: "°", color: "#7c8cff" },
  ], []);
  const loc = useMemo<ChartSeries[]>(() => [{ label: "Localization", unit: "%", color: "#2dd4bf", fill: true }], []);
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <LiveChart title="Speed and yaw rate" series={speed} data={() => get([1, 2])} softRange={SPEED_RANGE} />
      <LiveChart title="Steering angles" series={steer} data={() => get([6, 7])} softRange={STEER_RANGE} />
      <LiveChart title="Battery" series={battery} data={() => get([3])} yRange={[0, 100]} />
      <LiveChart title="Battery voltage and current" series={power} data={() => get([4, 5])} />
      <LiveChart title="Localization score" series={loc} data={() => get([8])} yRange={[0, 100]} className="xl:col-span-2" />
    </div>
  );
}

function CamerasTab({ agvId, cameras, online }: { agvId: number; cameras: string[]; online: boolean }) {
  const setExtra = useUi((s) => s.setExtraStreams);
  const [shown, setShown] = useState(true);
  useEffect(() => {
    setExtra(online ? [`detections:${agvId}`] : []);
    return () => setExtra([]);
  }, [agvId, online, setExtra]);
  if (!cameras.length) return <EmptyState illustration="camera" title="No cameras reported by this AGV." />;
  if (!online) return <EmptyState illustration="camera" title="AGV offline" hint="Cameras come back when the AGV is online again." />;
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 text-sm text-muted">
        <span>Live video straight from the AGV, with its detections.</span>
        <Button size="sm" className="ml-auto" onClick={() => setShown((s) => !s)} aria-pressed={shown}>
          {shown ? "Hide detections" : "Show detections"}
        </Button>
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        {cameras.slice(0, 2).map((c) => (
          <CameraFeed key={c} agvId={agvId} camera={c} showDetections={shown} cinematic />
        ))}
      </div>
    </div>
  );
}

function Fact({ label, value, mono = true }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="flex justify-between gap-3 border-b border-border/60 py-1.5 text-sm last:border-0">
      <span className="text-muted">{label}</span>
      <span className={mono ? "font-mono tabular-nums" : ""}>{value}</span>
    </div>
  );
}

function OverviewTab({ agvId }: { agvId: number }) {
  const agv = useTelemetry((s) => s.agvs[agvId]);
  const allAlarms = useTelemetry((s) => s.alarms);
  const alarms = Object.values(allAlarms).filter((a) => a.agv_id === agvId);
  const st = agv?.status;
  const info = agv?.info;
  const m = st?.mission;
  const steps = m?.step_count ?? 0;
  return (
    <div className="grid gap-4 xl:grid-cols-3">
      <Card>
        <CardHeader>
          <CardTitle>Identity</CardTitle>
          <Cpu className="h-4 w-4 text-muted" aria-hidden />
        </CardHeader>
        <CardContent className="pt-2">
          <Fact label="Model" value={info?.model || "–"} />
          <Fact label="Software" value={info?.sw_version || "–"} />
          <Fact label="Firmware" value={info?.fw_version || "–"} />
          <Fact label="Cameras" value={(info?.cameras ?? []).join(", ") || "–"} />
          <Fact label="Link" value={st?.link ? `${st.link.type}${st.link.rssi_dbm != null ? ` ${Math.round(st.link.rssi_dbm)} dBm` : ""}` : "–"} />
          <Fact label="Simulated" value={info?.simulated ? "yes" : "no"} />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Position</CardTitle>
          <MapPin className="h-4 w-4 text-muted" aria-hidden />
        </CardHeader>
        <CardContent className="pt-2">
          <Fact label="Pose" value={st?.pose ? `${(st.pose.x ?? 0).toFixed(2)}, ${(st.pose.y ?? 0).toFixed(2)} m · ${(((st.pose.theta ?? 0) * 180) / Math.PI).toFixed(0)}°` : "–"} />
          <Fact label="Lane / node" value={`${st?.current_lane || "–"} / ${st?.current_node || "–"}`} />
          <Fact label="Map" value={st?.map_id || "–"} />
          <Fact label="Route graph" value={st?.route_graph_version != null ? `v${st.route_graph_version}` : "–"} />
          <Fact label="Localization" value={st?.localization_score != null ? `${Math.round(st.localization_score * 100)} %` : "–"} />
          <Fact label="Loaded" value={st?.loaded ? "yes" : "no"} />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Mission</CardTitle>
          <ListTree className="h-4 w-4 text-muted" aria-hidden />
        </CardHeader>
        <CardContent className="space-y-3 pt-2">
          {m?.mission_id ? (
            <>
              <div className="flex items-baseline justify-between">
                <span className="font-semibold">{m.mission_id}</span>
                <span className="text-xs capitalize text-muted">{m.state}</span>
              </div>
              <ol className="flex gap-1" aria-label="Mission steps">
                {Array.from({ length: steps }, (_, i) => (
                  <li
                    key={i}
                    className={
                      i < (m.step ?? 0)
                        ? "h-2 grow rounded-full bg-accent/70"
                        : i === (m.step ?? 0)
                          ? "h-2 grow animate-pulse rounded-full bg-accent shadow-[0_0_10px_var(--fcs-accent-glow)]"
                          : "h-2 grow rounded-full bg-panel-2"
                    }
                    aria-label={`Step ${i + 1}${i === (m.step ?? 0) ? " (current)" : i < (m.step ?? 0) ? " (done)" : ""}`}
                  />
                ))}
              </ol>
              <p className="text-sm text-muted">
                Step {(m.step ?? 0) + 1} of {steps}
              </p>
            </>
          ) : (
            <EmptyState title="No mission running." className="py-1" />
          )}
          <div>
            <div className="mb-1 text-xs font-semibold uppercase tracking-[0.08em] text-muted">Active alarms</div>
            {alarms.length === 0 ? (
              <p className="text-sm text-muted">None.</p>
            ) : (
              <ul className="space-y-1 text-sm">
                {alarms.map((a) => (
                  <li key={a.code} className="flex gap-2">
                    <span className="font-mono text-xs text-st-fault">{a.code}</span>
                    <span className="truncate">{a.message}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

function ParamsTab({ agvId }: { agvId: number }) {
  const canEdit = useCan("tuning");
  const [draft, setDraft] = useState<Record<string, number>>({});
  return <ParamsCard agvId={agvId} canEdit={canEdit} draft={draft} setDraft={setDraft} />;
}

export function AgvDetail() {
  const selected = useUi((s) => s.selected);
  const select = useUi((s) => s.select);
  const setScreen = useUi((s) => s.setScreen);
  const roster = useAgvRoster();
  const [tab, setTab] = useState<Tab>("overview");
  const agv = useTelemetry((s) => (selected != null ? s.agvs[selected] : undefined));
  const config = useTelemetry((s) => s.config);
  const codes = useTelemetry((s) => Object.values(s.alarms).filter((a) => a.agv_id === selected).map((a) => a.code).join("|"));
  const now = useNow();
  const gl = useMemo(() => webglAvailable(), []);

  if (selected == null || !agv) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-4 p-6">
        <EmptyState illustration="fleet" title="Pick an AGV" hint="Choose an AGV to see its live 3D model, cameras, telemetry, parameters and diagnostics." />
        <div className="flex max-w-2xl flex-wrap justify-center gap-2">
          {roster.map((a) => (
            <Button key={a.agv_id} onClick={() => select(a.agv_id)}>
              <Bot className="h-4 w-4" aria-hidden /> {a.name}
            </Button>
          ))}
        </div>
      </div>
    );
  }
  const st = agv.status;
  const stale = isStale(agv, config, now);
  const look = statusLook(st?.state, agv.online, stale);
  const v = st?.velocity;
  const speed = v ? Math.hypot(v.vx ?? 0, v.vy ?? 0) : 0;
  const hotspot = firstHotspot(codes ? codes.split("|") : []);
  const disabled = !agv.online;

  return (
    <div className="flex h-full min-h-0 flex-col gap-3 overflow-y-auto p-3">
      {/* Hero */}
      <Card className="relative grid shrink-0 grid-cols-1 overflow-hidden lg:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
        <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(800px_300px_at_20%_50%,var(--fcs-accent-glow),transparent_70%)] opacity-40" aria-hidden />
        <div className="relative h-[300px]">
          {gl ? (
            <Suspense fallback={<Skeleton className="h-full rounded-none" />}>
              <AgvViewer agvId={selected} hotspot={hotspot} className="h-full" label={`Live 3D model of ${agv.name}`} />
            </Suspense>
          ) : (
            <EmptyState illustration="fleet" title="3D needs WebGL" className="h-full justify-center" />
          )}
          {hotspot && (
            <div className="absolute bottom-3 left-3 rounded-lg border border-[#ef4444]/50 bg-[#ef4444]/15 px-3 py-1.5 text-xs text-st-fault backdrop-blur">
              Attention: <strong>{HOTSPOT_LABEL[hotspot]}</strong>
            </div>
          )}
          <p className="absolute bottom-3 right-3 text-xs text-subtle">Drag to rotate</p>
        </div>
        <motion.div className="relative flex flex-col gap-4 p-5" initial={{ opacity: 0, x: 16 }} animate={{ opacity: 1, x: 0 }} transition={{ duration: MOTION.slow, ease: MOTION.ease }}>
          <div className="flex items-center gap-2">
            <Button size="sm" variant="ghost" onClick={() => setScreen("fleet")} aria-label="Back to the fleet">
              <ArrowLeft className="h-4 w-4" aria-hidden />
            </Button>
            <select className="h-9 rounded-md border px-2 text-sm" value={selected} onChange={(e) => select(Number(e.target.value))} aria-label="AGV">
              {roster.map((a) => (
                <option key={a.agv_id} value={a.agv_id}>
                  {a.name}
                </option>
              ))}
            </select>
          </div>
          <div className="flex items-center gap-4">
            <div className="min-w-0 grow">
              <h2 className="truncate text-display font-semibold">{agv.name}</h2>
              <div className="mt-2 flex flex-wrap items-center gap-3">
                <StatusChip look={look} size="lg" />
                <span className="flex items-center gap-1.5 text-sm text-muted">
                  <SignalBars rssi={st?.link?.rssi_dbm} wired={st?.link?.type === "wired"} online={agv.online} />
                  {agv.online ? (st?.link?.type ?? "link") : "offline"}
                </span>
              </div>
            </div>
            <BatteryRing pct={st?.battery?.pct} charging={st?.battery?.charging ?? false} size={84} />
          </div>
          <div className="grid grid-cols-3 gap-3">
            {[
              { label: "Speed", value: speed, dec: 2, unit: " m/s", icon: Gauge },
              { label: "Localization", value: st?.localization_score != null ? st.localization_score * 100 : null, dec: 0, unit: " %", icon: Activity },
              { label: "Battery", value: st?.battery?.voltage_v ?? null, dec: 1, unit: " V", icon: Activity },
            ].map((k) => (
              <div key={k.label} className="rounded-lg border border-border bg-panel-2/50 px-3 py-2">
                <div className="text-xs text-muted">{k.label}</div>
                <NumberTicker value={k.value} decimals={k.dec} suffix={k.unit} className="text-heading font-semibold" />
              </div>
            ))}
          </div>
          <div className="mt-auto flex flex-wrap gap-2">
            {st?.state === "PAUSED" ? (
              <Button variant="success" disabled={disabled} onClick={() => void runCommand({ agvId: selected, command: "resume" }, `${agv.name}: resumed`)}>
                <Play className="h-4 w-4" aria-hidden /> Resume
              </Button>
            ) : (
              <Button variant="warning" disabled={disabled || st?.state !== "RUNNING_MISSION"} onClick={() => void runCommand({ agvId: selected, command: "pause" }, `${agv.name}: paused`)}>
                <Pause className="h-4 w-4" aria-hidden /> Pause
              </Button>
            )}
            <Button variant="primary" disabled={disabled} onClick={() => setScreen("drive")}>
              <Gamepad2 className="h-4 w-4" aria-hidden /> Drive manually
            </Button>
            <Button variant="danger" disabled={disabled} onClick={() => void runCommand({ agvId: selected, command: "soft_estop" }, `${agv.name}: soft E-stop latched`)}>
              <OctagonX className="h-4 w-4" aria-hidden /> Soft E-stop
            </Button>
          </div>
        </motion.div>
      </Card>

      <Tabs
        label="AGV detail sections"
        value={tab}
        onChange={setTab}
        className="self-start"
        items={[
          { id: "overview", label: "Overview", icon: <Bot className="h-4 w-4" aria-hidden /> },
          { id: "cameras", label: "Cameras", icon: <Camera className="h-4 w-4" aria-hidden /> },
          { id: "telemetry", label: "Telemetry", icon: <Activity className="h-4 w-4" aria-hidden /> },
          { id: "params", label: "Parameters", icon: <SlidersHorizontal className="h-4 w-4" aria-hidden /> },
          { id: "diagnostics", label: "Diagnostics", icon: <Cpu className="h-4 w-4" aria-hidden /> },
          { id: "logs", label: "Logs", icon: <ScrollText className="h-4 w-4" aria-hidden /> },
        ]}
      />

      <motion.div key={`${tab}-${selected}`} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: MOTION.base, ease: MOTION.ease }} role="tabpanel">
        {tab === "overview" && <OverviewTab agvId={selected} />}
        {tab === "cameras" && <CamerasTab agvId={selected} cameras={agv.info?.cameras ?? []} online={agv.online} />}
        {tab === "telemetry" && <TelemetryTab agvId={selected} />}
        {tab === "params" && <ParamsTab agvId={selected} />}
        {tab === "diagnostics" && (
          <div className="space-y-4">
            <HealthTab agvId={selected} />
            <FaultsTab agvId={selected} />
          </div>
        )}
        {tab === "logs" && (
          <div className="space-y-4">
            <LogsTab agvId={selected} />
            <EventsTab agvId={selected} />
          </div>
        )}
      </motion.div>
    </div>
  );
}
