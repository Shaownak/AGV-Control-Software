import { Activity, BatteryCharging, Box, CircleAlert, Gauge, Play, Search, Square, Wifi } from "lucide-react";
import { LayoutGroup, motion } from "motion/react";
import { lazy, Suspense, useCallback, useMemo, useState } from "react";

import { isStale, useTelemetry, type AgvLive } from "../api/telemetry";
import { AgvCard } from "../components/AgvCard";
import { AlarmDrawer } from "../components/AlarmDrawer";
import { ContextPanel } from "../components/ContextPanel";
import { EmptyState, LoadingState } from "../components/ui/state";
import { KpiTile } from "../design-system/DataViz";
import { Skeleton } from "../design-system/Skeleton";
import { Tabs } from "../design-system/Tabs";
import { MOTION, STATUS_HEX } from "../design-system/tokens";
import { useRouteGraphForMap } from "../api/queries";
import { useFleetCounts, useKpiHistory, useMissionsToday } from "../fleet/kpis";
import { useNow } from "../hooks";
import { cn } from "../lib/utils";
import { FleetMap } from "../map/FleetMap";
import { usePrefs } from "../prefs";
import { statusLook } from "../status";
import { useUi } from "../store";
import { webglAvailable } from "../three/quality";

const FleetScene3D = lazy(() => import("../three/FleetScene3D").then((m) => ({ default: m.FleetScene3D })));

type Filter = "all" | "running" | "attention" | "offline";

export function matchesFilter(agv: AgvLive, filter: Filter, stale: boolean): boolean {
  const tone = statusLook(agv.status?.state, agv.online, stale).tone;
  if (filter === "running") return tone === "running";
  if (filter === "attention") return tone === "fault" || tone === "warning";
  if (filter === "offline") return tone === "offline";
  return true;
}

function KpiStrip() {
  const c = useFleetCounts();
  const h = useKpiHistory();
  const missions = useMissionsToday();
  const uptime = h.seenSeconds > 0 ? (100 * h.upSeconds) / h.seenSeconds : null;
  return (
    <div className="grid shrink-0 grid-cols-3 gap-2 px-3 pt-3 lg:grid-cols-6 2xl:gap-3" aria-label="Fleet KPIs" role="group">
      <KpiTile testId="kpi-online" label={`AGVs online / ${c.total}`} value={c.online} icon={<Wifi className="h-5 w-5" />} spark={h.online} />
      <KpiTile testId="kpi-running" label="Running" value={c.running} icon={<Play className="h-5 w-5" />} spark={h.running} tone={STATUS_HEX.running} />
      <KpiTile testId="kpi-charging" label="Charging" value={c.charging} icon={<BatteryCharging className="h-5 w-5" />} spark={h.charging} tone={STATUS_HEX.warning} />
      <KpiTile testId="kpi-fault" label="Fault / E-stop" value={c.fault} icon={<CircleAlert className="h-5 w-5" />} spark={h.fault} tone={STATUS_HEX.fault} />
      <KpiTile testId="kpi-missions" label="Missions today" value={missions} icon={<Activity className="h-5 w-5" />} tone="var(--fcs-accent-2)" />
      <KpiTile testId="kpi-uptime" label="Fleet uptime" value={uptime} decimals={1} suffix=" %" icon={<Gauge className="h-5 w-5" />} />
    </div>
  );
}

function ViewFallback() {
  return (
    <div className="glass-1 flex h-full flex-col gap-3 rounded-xl p-4" role="status" aria-live="polite">
      <span className="sr-only">Loading the 3D view…</span>
      <Skeleton className="h-full" />
    </div>
  );
}

export function FleetOverview() {
  const agvs = useTelemetry((s) => s.agvs);
  const config = useTelemetry((s) => s.config);
  const connection = useTelemetry((s) => s.connection);
  const selected = useUi((s) => s.selected);
  const select = useUi((s) => s.select);
  const setScreen = useUi((s) => s.setScreen);
  const view = usePrefs((s) => s.fleetView);
  const setView = usePrefs((s) => s.setFleetView);
  const [filter, setFilter] = useState<Filter>("all");
  const [q, setQ] = useState("");
  const now = useNow();
  const gl = useMemo(() => webglAvailable(), []);
  const show3d = view === "3d" && gl;
  const open = useCallback(
    (id: number) => {
      select(id);
      setScreen("agv");
    },
    [select, setScreen],
  );

  const list = Object.values(agvs).sort((a, b) => a.agv_id - b.agv_id);
  const mainMap = useTelemetry((s) => Object.values(s.agvs).find((a) => a.status?.map_id)?.status?.map_id ?? null);
  const graph = useRouteGraphForMap(mainMap);
  const shown = list.filter((a) => matchesFilter(a, filter, isStale(a, config, now)) && (!q || a.name.toLowerCase().includes(q.toLowerCase())));

  return (
    <div className="flex h-full min-h-0 flex-col">
      <KpiStrip />
      <div className="flex min-h-0 grow gap-3 p-3">
        <aside className="flex w-[16.5rem] shrink-0 flex-col gap-2 2xl:w-[19rem]" aria-label="AGVs">
          <div className="flex items-center gap-2">
            <label className="relative grow">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-subtle" aria-hidden />
              <input className="h-10 w-full rounded-lg border pl-9 pr-3 text-sm" placeholder="Search AGVs" aria-label="Search AGVs" value={q} onChange={(e) => setQ(e.target.value)} />
            </label>
          </div>
          <Tabs
            size="sm"
            label="Filter AGVs"
            value={filter}
            onChange={setFilter}
            className="w-full justify-between"
            items={[
              { id: "all", label: "All" },
              { id: "running", label: "Running" },
              { id: "attention", label: "Attention" },
              { id: "offline", label: "Offline" },
            ]}
          />
          <div className="-mr-1 flex min-h-0 grow flex-col gap-2 overflow-y-auto pb-1 pr-1">
            {list.length === 0 &&
              (connection === "open" ? (
                <EmptyState
                  illustration="fleet"
                  title="No AGVs seen yet."
                  hint="AGVs appear here when they are switched on and reach the PC over the network (and are registered in Settings)."
                />
              ) : (
                <LoadingState label="Connecting to the backend…" lines={6} />
              ))}
            {list.length > 0 && shown.length === 0 && <EmptyState illustration="search" title="No AGV matches." hint="Change the filter or the search." />}
            <LayoutGroup>
              {shown.map((agv, i) => (
                <motion.div
                  key={agv.agv_id}
                  layout="position"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: MOTION.base, delay: Math.min(i, 10) * 0.025, ease: MOTION.ease }}
                >
                  <AgvCard agv={agv} stale={isStale(agv, config, now)} now={now} selected={agv.agv_id === selected} onSelect={select} onOpen={open} />
                </motion.div>
              ))}
            </LayoutGroup>
          </div>
        </aside>

        <section className="relative min-w-0 grow" aria-label="Fleet view">
          <div className="absolute left-3 top-3 z-10">
            <Tabs
              size="sm"
              label="Fleet view"
              value={show3d ? "3d" : "2d"}
              onChange={(v) => setView(v)}
              items={[
                { id: "2d", label: "2D", icon: <Square className="h-3.5 w-3.5" aria-hidden />, testId: "view-2d" },
                { id: "3d", label: "3D", icon: <Box className="h-3.5 w-3.5" aria-hidden />, disabled: !gl, testId: "view-3d" },
              ]}
            />
          </div>
          {!gl && view === "3d" && <p className="absolute left-3 top-14 z-10 rounded-md bg-panel-3 px-2 py-1 text-xs text-muted">3D needs WebGL, which is not available here: showing the 2D map.</p>}
          <motion.div
            key={show3d ? "3d" : "2d"}
            className="h-full"
            initial={{ opacity: 0, scale: show3d ? 1.02 : 0.99 }}
            animate={{ opacity: 1, scale: 1 }}
            transition={{ duration: 0.35, ease: MOTION.ease }}
          >
            {show3d ? (
              <Suspense fallback={<ViewFallback />}>
                <FleetScene3D className={cn("h-full")} />
              </Suspense>
            ) : (
              <FleetMap className="h-full" graph={graph.data ?? null} />
            )}
          </motion.div>
        </section>

        <aside className="w-[19rem] shrink-0 2xl:w-[22rem]" aria-label="Selected AGV">
          <ContextPanel />
        </aside>
      </div>
      <AlarmDrawer />
    </div>
  );
}
