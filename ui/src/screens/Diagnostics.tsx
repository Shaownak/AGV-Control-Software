// Diagnostics v1 (P2.4): health checklist + self-test, active faults with the library's cause and fix steps,
// AGV log viewer with export, event history, and the searchable fault-code library.
import { CircleAlert, CircleCheck, CircleHelp, Clock, Download, Play, RefreshCw, Search, TriangleAlert } from "lucide-react";
import { motion } from "motion/react";
import { lazy, Suspense, useMemo, useState } from "react";

import { useAuth } from "../api/auth";
import { useCan } from "../api/permissions";
import { ApiError } from "../api/client";
import { sendCommand, useAgvEvents, useAgvLogs, useDiagnostics, useFaultLibrary } from "../api/queries";
import { isStale, useTelemetry } from "../api/telemetry";
import type { FaultInfo, HealthReportOut, LogRecordOut } from "../api/types";
import { StatusBadge } from "../components/StatusBadge";
import { Button } from "../components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card";
import { EmptyState, ErrorState, LoadingState, queryState } from "../components/ui/state";
import { useNow } from "../hooks";
import { apiBase } from "../lib/config";
import { ProgressRing } from "../design-system/DataViz";
import { Skeleton } from "../design-system/Skeleton";
import { Tabs } from "../design-system/Tabs";
import { STATUS_HEX } from "../design-system/tokens";
import { cn } from "../lib/utils";
import { firstHotspot, HOTSPOT_LABEL } from "../three/hotspots";
import { webglAvailable } from "../three/quality";
import { statusLook } from "../status";
import { toast, useUi } from "../store";
import {
  filenameFromDisposition,
  filterFaults,
  filterLogs,
  formatUptime,
  healthScore,
  HEALTH_STALE_S,
  LOG_WINDOWS,
  windowSince,
  worstLevel,
  type HealthLevel,
  type LogWindow,
} from "./diagnosticsLogic";

const AgvViewer = lazy(() => import("../three/AgvViewer").then((m) => ({ default: m.AgvViewer })));

type Tab = "health" | "faults" | "logs" | "events" | "library";
const TABS: { id: Tab; label: string }[] = [
  { id: "health", label: "Health" },
  { id: "faults", label: "Faults" },
  { id: "logs", label: "Logs" },
  { id: "events", label: "Events" },
  { id: "library", label: "Fault library" },
];

const LEVEL_LOOK: Record<HealthLevel, { icon: typeof CircleCheck; cls: string; label: string }> = {
  ok: { icon: CircleCheck, cls: "text-st-running", label: "OK" },
  warn: { icon: TriangleAlert, cls: "text-st-warning", label: "Warning" },
  error: { icon: CircleAlert, cls: "text-st-fault", label: "Error" },
  stale: { icon: CircleHelp, cls: "text-st-offline", label: "No data" },
};

const SEVERITY_CLS: Record<string, string> = {
  critical: "bg-st-fault/20 text-st-fault border-st-fault/50",
  error: "bg-st-fault/15 text-st-fault border-st-fault/40",
  warning: "bg-st-warning/15 text-st-warning border-st-warning/40",
  info: "bg-st-idle/15 text-st-idle border-st-idle/40",
};

const LOG_LEVEL_CLS: Record<string, string> = {
  debug: "text-muted",
  info: "text-fg",
  warning: "text-st-warning",
  error: "text-st-fault",
  critical: "text-st-fault font-semibold",
};

const field = "h-9 rounded-md border border-border bg-panel-2 px-2 text-sm text-fg outline-none focus:border-fg/45";

function time(ts: number): string {
  return new Date(ts * 1000).toLocaleTimeString();
}

function dateTime(ts: number): string {
  return new Date(ts * 1000).toLocaleString();
}

// ------------------------------------------------------------------ health

const RING_WARN = 75;
const RING_BAD = 90;

function MetricRing({ label, pct, text }: { label: string; pct: number | null; text: string }) {
  const color = pct == null ? STATUS_HEX.offline : pct >= RING_BAD ? STATUS_HEX.fault : pct >= RING_WARN ? STATUS_HEX.warning : STATUS_HEX.running;
  return (
    <div className="flex items-center gap-3 rounded-xl border border-border bg-panel-2/50 px-3 py-2">
      <ProgressRing value={pct == null ? null : pct / 100} size={40} stroke={4} color={color} label={`${label} ${text}`} />
      <div>
        <div className="text-xs text-muted">{label}</div>
        <div className="font-mono text-sm">{text}</div>
      </div>
    </div>
  );
}

function HealthChecks({ report, animate = false }: { report: HealthReportOut; animate?: boolean }) {
  const checks = report.checks ?? [];
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-2 text-sm lg:grid-cols-5">
        <MetricRing label="CPU" pct={report.cpu_pct ?? null} text={`${Math.round(report.cpu_pct ?? 0)} %`} />
        <MetricRing label="Temperature" pct={report.cpu_temp_c != null ? (report.cpu_temp_c / 85) * 100 : null} text={`${Math.round(report.cpu_temp_c ?? 0)} °C`} />
        <MetricRing label="Memory" pct={report.mem_pct ?? null} text={`${Math.round(report.mem_pct ?? 0)} %`} />
        <MetricRing label="Disk" pct={report.disk_pct ?? null} text={`${Math.round(report.disk_pct ?? 0)} %`} />
        <div className="flex items-center gap-3 rounded-xl border border-border bg-panel-2/50 px-3 py-2">
          <Clock className="h-5 w-5 text-muted" aria-hidden />
          <div>
            <div className="text-xs text-muted">Uptime</div>
            <div className="font-mono text-sm">{formatUptime(report.uptime_s)}</div>
          </div>
        </div>
      </div>
      <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border" aria-label="Component health">
        {checks.map((c, i) => {
          const look = LEVEL_LOOK[c.level];
          const Icon = look.icon;
          return (
            <motion.li
              key={c.name}
              className="flex items-center gap-3 bg-panel-2/30 px-3 py-2.5 text-sm"
              initial={animate ? { opacity: 0, x: -10 } : false}
              animate={{ opacity: 1, x: 0 }}
              transition={{ delay: animate ? i * 0.09 : 0, duration: 0.25 }}
            >
              <Icon className={cn("h-5 w-5 shrink-0", look.cls)} aria-label={look.label} />
              <span className="w-40 font-medium">{c.name.replace(/_/g, " ")}</span>
              <span className={cn("grow", c.level === "ok" ? "text-muted" : look.cls)}>{c.message}</span>
              {c.value != null && (
                <span className="font-mono text-xs text-muted">{Number.isInteger(c.value) ? c.value : c.value.toFixed(1)}</span>
              )}
            </motion.li>
          );
        })}
      </ul>
    </div>
  );
}

export function HealthTab({ agvId }: { agvId: number }) {
  const diag = useDiagnostics(agvId);
  const canTest = useCan("self_test");
  const [selfTest, setSelfTest] = useState<{ at: number; report: HealthReportOut } | null>(null);
  const [busy, setBusy] = useState(false);
  const d = diag.data;

  const runSelfTest = async () => {
    setBusy(true);
    try {
      const reply = await sendCommand({ agvId, command: "self_test" });
      if (!reply.ok) toast.error(`Self-test rejected: ${reply.message ?? ""}`);
      else {
        setSelfTest({ at: Date.now() / 1000, report: (reply.data as { report: HealthReportOut }).report });
        toast.ok(`AGV ${agvId}: self-test finished`);
      }
    } catch (err) {
      toast.error(`Self-test failed: ${err instanceof ApiError ? err.detail : String(err)}`);
    } finally {
      setBusy(false);
    }
  };

  const stale = d?.health_age_s == null || d.health_age_s > HEALTH_STALE_S;
  // Active faults cap the score as well: a warning fault keeps it below 85, an error / critical one below 45.
  const faultCap = (d?.faults ?? []).reduce((cap, f) => Math.min(cap, f.info?.severity === "error" || f.info?.severity === "critical" ? 45 : f.info?.severity === "warning" ? 80 : 95), 100);
  const raw = healthScore(d?.health?.checks ?? []);
  const score = raw == null ? null : Math.min(raw, faultCap);
  const codes = [...(d?.faults ?? []).map((f) => f.code), ...(d?.alarms ?? []).map((a) => a.code)];
  const hotspot = firstHotspot(codes);
  const gl = useMemo(() => webglAvailable(), []);
  const scoreColor = score == null ? STATUS_HEX.offline : score >= 85 ? STATUS_HEX.running : score >= 55 ? STATUS_HEX.warning : STATUS_HEX.fault;
  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-[auto_minmax(0,1fr)]">
        <div className="glass-1 flex flex-col items-center justify-center gap-2 rounded-xl px-8 py-5" data-testid="health-score">
          <ProgressRing value={score == null ? null : score / 100} size={150} stroke={12} color={scoreColor} label={score == null ? "Health score unknown" : `Health score ${score} of 100`}>
            <div className="text-center">
              <div className="font-mono text-display font-semibold leading-none" style={{ color: scoreColor }}>
                {score ?? "–"}
              </div>
              <div className="mt-1 text-xs text-muted">health score</div>
            </div>
          </ProgressRing>
          <span className="text-xs text-muted">{(d?.faults ?? []).length} active fault{(d?.faults ?? []).length === 1 ? "" : "s"}</span>
        </div>
        <div className="glass-1 relative h-56 overflow-hidden rounded-xl">
          {gl ? (
            <Suspense fallback={<Skeleton className="h-full rounded-none" />}>
              <AgvViewer agvId={agvId} hotspot={hotspot} className="h-full" label="3D model with fault hotspots" />
            </Suspense>
          ) : null}
          <div className={cn("absolute left-3 top-3 rounded-lg border px-2.5 py-1 text-xs backdrop-blur", hotspot ? "border-st-fault/50 bg-st-fault/15 text-st-fault" : "border-st-running/40 bg-st-running/10 text-st-running")}>
            {hotspot ? <>Fault hotspot: <strong>{HOTSPOT_LABEL[hotspot]}</strong></> : "No component fault"}
          </div>
        </div>
      </div>
      <div className="flex items-center gap-3">
        {d?.health ? (
          <span className={cn("text-sm", stale ? "text-st-offline" : "text-muted")}>
            Health report {stale ? "is stale: " : ""}received {Math.round(d.health_age_s ?? 0)} s ago
          </span>
        ) : (
          <span className="text-sm text-muted">{diag.isLoading ? "Loading…" : "No health report from this AGV yet."}</span>
        )}
        <Button className="ml-auto" disabled={!canTest || busy || !d?.online} onClick={() => void runSelfTest()} title={canTest ? "" : "Self-test needs an engineer"}>
          <Play className="h-4 w-4" aria-hidden /> {busy ? "Running…" : "Run self-test"}
        </Button>
      </div>
      {d?.health && <HealthChecks report={d.health} />}
      {busy && (
        <Card data-testid="self-test-running">
          <CardHeader>
            <CardTitle>Self-test running…</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {[0, 1, 2, 3, 4].map((i) => (
              <div key={i} className="flex items-center gap-3">
                <span className="h-4 w-4 animate-spin rounded-full border-2 border-fg/60 border-t-transparent" aria-hidden />
                <Skeleton className="h-3.5" />
              </div>
            ))}
          </CardContent>
        </Card>
      )}
      {selfTest && (
        <Card>
          <CardHeader>
            <CardTitle>Self-test result {time(selfTest.at)}</CardTitle>
            <span className={cn("text-sm font-semibold", LEVEL_LOOK[worstLevel(selfTest.report.checks ?? [])].cls)}>
              {LEVEL_LOOK[worstLevel(selfTest.report.checks ?? [])].label}
            </span>
          </CardHeader>
          <CardContent>
            <HealthChecks report={selfTest.report} animate />
          </CardContent>
        </Card>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ faults

function FaultCard({ info, code, source, message }: { info: FaultInfo | null | undefined; code: string; source?: string; message?: string }) {
  return (
    <div className={cn("relative overflow-hidden rounded-xl border bg-panel p-4 pl-5", info?.severity === "critical" || info?.severity === "error" ? "border-st-fault/40" : info?.severity === "warning" ? "border-st-warning/40" : "border-border")}>
      <span className={cn("absolute inset-y-0 left-0 w-1", info?.severity === "critical" || info?.severity === "error" ? "bg-[#ef4444]" : info?.severity === "warning" ? "bg-[#f59e0b]" : "bg-[#3b82f6]")} aria-hidden />
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-sm font-semibold">{code}</span>
        {info && <span className={cn("rounded-full border px-2 text-xs font-semibold capitalize", SEVERITY_CLS[info.severity])}>{info.severity}</span>}
        {info && <span className="rounded-full bg-panel-2 px-2 text-xs capitalize text-muted">{info.category}</span>}
        {info?.stops_motion && <span className="rounded-full bg-st-fault/15 px-2 text-xs text-st-fault">stops motion</span>}
        {source && <span className="ml-auto text-xs text-muted">{source === "arduino" ? "reported by the Arduino" : "alarm"}</span>}
      </div>
      <div className="mt-1 font-medium">{info?.title ?? message ?? code}</div>
      {info ? (
        <>
          <p className="mt-1 text-sm text-muted">{info.cause}</p>
          <div className="mt-3 text-xs font-medium text-muted">Suggested fix</div>
          <ol className="mt-1.5 space-y-1.5 text-sm">
            {(info.fix ?? []).map((step, i) => (
              <li key={step} className="flex gap-2.5">
                <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-md border border-border bg-panel-2 font-mono text-xs text-muted">{i + 1}</span>
                <span>{step}</span>
              </li>
            ))}
          </ol>
        </>
      ) : (
        <p className="mt-1 text-sm text-muted">Not in the fault library; check the AGV logs.</p>
      )}
    </div>
  );
}

export function FaultsTab({ agvId }: { agvId: number }) {
  const diag = useDiagnostics(agvId);
  const faults = diag.data?.faults ?? [];
  const state = queryState(diag, { what: "the diagnostics" });
  if (state) return state;
  if (faults.length === 0) {
    return (
      <EmptyState illustration="clear" title="No active faults." hint="This AGV reports no faults from the agent or the Arduino." />
    );
  }
  return (
    <div className="grid gap-3 xl:grid-cols-2">
      {faults.map((f) => (
        <FaultCard key={`${f.source}-${f.code}`} info={f.info} code={f.code} source={f.source} message={f.message} />
      ))}
    </div>
  );
}

// ------------------------------------------------------------------ logs

async function exportLogs(agvId: number, since: number): Promise<void> {
  const token = useAuth.getState().token ?? "";
  const res = await fetch(`${apiBase()}/api/v1/logs/${agvId}/export?since=${since}&min_level=debug`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  const name = filenameFromDisposition(res.headers.get("Content-Disposition"), `agv_${agvId}_logs.log`);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function LogsTab({ agvId }: { agvId: number }) {
  const [window, setWindow] = useState<LogWindow>("1h");
  const [minLevel, setMinLevel] = useState("info");
  const [text, setText] = useState("");
  const [nowMs, setNowMs] = useState(() => Date.now());
  const since = windowSince(window, nowMs);
  const logs = useAgvLogs(agvId, since, minLevel);
  const rows: LogRecordOut[] = filterLogs(logs.data?.records ?? [], text);

  return (
    <div className="flex min-h-0 flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <select className={field} value={window} onChange={(e) => setWindow(e.target.value as LogWindow)} aria-label="Time window">
          {LOG_WINDOWS.map((w) => (
            <option key={w.id} value={w.id}>
              Last {w.label}
            </option>
          ))}
        </select>
        <select className={field} value={minLevel} onChange={(e) => setMinLevel(e.target.value)} aria-label="Minimum level">
          {["debug", "info", "warning", "error"].map((l) => (
            <option key={l} value={l}>
              {l} and above
            </option>
          ))}
        </select>
        <label className="relative grow">
          <Search className="pointer-events-none absolute left-2 top-2.5 h-4 w-4 text-muted" aria-hidden />
          <input className={cn(field, "w-full pl-8")} placeholder="Search messages" value={text} onChange={(e) => setText(e.target.value)} aria-label="Search logs" />
        </label>
        <Button onClick={() => setNowMs(Date.now())} disabled={logs.isFetching}>
          <RefreshCw className={cn("h-4 w-4", logs.isFetching && "animate-spin")} aria-hidden /> Refresh
        </Button>
        <Button
          onClick={() =>
            void exportLogs(agvId, since).then(
              () => toast.ok("Log file saved"),
              (e: unknown) => toast.error(`Export failed: ${String(e)}`),
            )
          }
        >
          <Download className="h-4 w-4" aria-hidden /> Export
        </Button>
      </div>
      {logs.error ? <ErrorState error={logs.error} what="the logs" onRetry={() => void logs.refetch()} /> : null}
      <div className="min-h-0 grow overflow-y-auto rounded-md border border-border">
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-panel-2 text-left text-xs text-muted">
            <tr>
              <th className="px-2 py-1.5">Time</th>
              <th className="px-2 py-1.5">Level</th>
              <th className="px-2 py-1.5">Source</th>
              <th className="px-2 py-1.5">Message</th>
            </tr>
          </thead>
          <tbody className="font-mono text-xs">
            {rows.map((r, i) => (
              <tr key={`${r.stamp}-${i}`} className="border-t border-border/60 align-top">
                <td className="whitespace-nowrap px-2 py-1 text-muted">{time(r.stamp)}</td>
                <td className={cn("px-2 py-1 uppercase", LOG_LEVEL_CLS[r.level])}>{r.level}</td>
                <td className="px-2 py-1 text-muted">{r.source}</td>
                <td className={cn("px-2 py-1", LOG_LEVEL_CLS[r.level])}>{r.message}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {logs.isLoading && <LoadingState label="Loading logs…" />}
        {!logs.isLoading && !logs.error && rows.length === 0 && (
          <EmptyState title="No log records in this window." hint="Pick a longer window or a lower level." />
        )}
      </div>
      <p className="text-xs text-muted">
        {rows.length} record{rows.length === 1 ? "" : "s"}
        {logs.data?.truncated ? " (limit reached: narrow the window or raise the level)" : ""}
      </p>
    </div>
  );
}

// ------------------------------------------------------------------ events and library

export function EventsTab({ agvId }: { agvId: number }) {
  const events = useAgvEvents(agvId);
  const list = events.data ?? [];
  return (
    <div className="overflow-y-auto rounded-md border border-border">
      <table className="w-full text-sm">
        <thead className="sticky top-0 bg-panel-2 text-left text-xs text-muted">
          <tr>
            <th className="px-2 py-1.5">Time</th>
            <th className="px-2 py-1.5">Kind</th>
            <th className="px-2 py-1.5">Message</th>
            <th className="px-2 py-1.5">User</th>
          </tr>
        </thead>
        <tbody>
          {list.map((e) => (
            <tr key={e.id} className="border-t border-border/60">
              <td className="whitespace-nowrap px-2 py-1 font-mono text-xs text-muted">{dateTime(e.ts)}</td>
              <td className="px-2 py-1 text-muted">{e.kind}</td>
              <td className="px-2 py-1">{e.message}</td>
              <td className="px-2 py-1 text-muted">{e.user}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {queryState(events, { what: "the events", isEmpty: (d) => d.length === 0, empty: <EmptyState title="No events recorded for this AGV." /> })}
    </div>
  );
}

function LibraryTab() {
  const lib = useFaultLibrary();
  const [text, setText] = useState("");
  const [category, setCategory] = useState("");
  const all = lib.data ?? [];
  const categories = [...new Set(all.map((f) => f.category))].sort();
  const shown = filterFaults(all, text, category);
  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        <label className="relative grow">
          <Search className="pointer-events-none absolute left-2 top-2.5 h-4 w-4 text-muted" aria-hidden />
          <input className={cn(field, "w-full pl-8")} placeholder="Search code, title or cause" value={text} onChange={(e) => setText(e.target.value)} aria-label="Search fault library" />
        </label>
        <select className={field} value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category">
          <option value="">All categories</option>
          {categories.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
      </div>
      <div className="grid gap-3 xl:grid-cols-2">
        {shown.map((f) => (
          <FaultCard key={f.code} info={f} code={f.code} />
        ))}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ screen

export function AgvPicker() {
  const agvs = useTelemetry((s) => s.agvs);
  const config = useTelemetry((s) => s.config);
  const { selected, select } = useUi();
  const now = useNow();
  const list = Object.values(agvs).sort((a, b) => a.agv_id - b.agv_id);
  return (
    <Card className="flex min-h-0 flex-col">
      <CardHeader>
        <CardTitle>AGVs</CardTitle>
      </CardHeader>
      <CardContent className="space-y-1 overflow-y-auto">
        {list.length === 0 && <EmptyState title="No AGVs seen yet." />}
        {list.map((a) => {
          const stale = isStale(a, config, now);
          const faults = (a.status?.active_alarms ?? 0) > 0;
          return (
            <button
              key={a.agv_id}
              type="button"
              onClick={() => select(a.agv_id)}
              aria-pressed={a.agv_id === selected}
              className={cn("flex w-full items-center gap-2 rounded-md border px-2 py-2 text-left text-sm", a.agv_id === selected ? "border-fg/40 bg-panel-2" : "border-border")}
            >
              <span className="grow font-medium">{a.name}</span>
              {faults && <CircleAlert className="h-4 w-4 text-st-fault" aria-label="active alarms" />}
              <StatusBadge look={statusLook(a.status?.state, a.online, stale)} />
            </button>
          );
        })}
      </CardContent>
    </Card>
  );
}

export function Diagnostics() {
  const selected = useUi((s) => s.selected);
  const name = useTelemetry((s) => (selected != null ? s.agvs[selected]?.name : undefined));
  const [tab, setTab] = useState<Tab>("health");
  const needsAgv = tab !== "library";

  return (
    <div className="grid h-full min-h-0 grid-cols-[13rem_minmax(0,1fr)] gap-3 p-3 2xl:grid-cols-[16rem_minmax(0,1fr)]">
      <AgvPicker />
      <Card className="flex min-h-0 flex-col">
        <div className="flex items-center gap-2 border-b border-border px-3 py-2">
          <Tabs size="sm" label="Diagnostics sections" value={tab} onChange={setTab} items={TABS} />
          <span className="ml-auto flex items-center gap-1 text-sm text-muted">
            <Clock className="h-4 w-4" aria-hidden /> {needsAgv ? (name ?? "Select an AGV") : "All codes"}
          </span>
        </div>
        <div className="flex min-h-0 grow flex-col overflow-y-auto p-3">
          {needsAgv && selected == null ? (
            <p className="text-sm text-muted">Select an AGV on the left.</p>
          ) : (
            <>
              {tab === "health" && selected != null && <HealthTab agvId={selected} />}
              {tab === "faults" && selected != null && <FaultsTab agvId={selected} />}
              {tab === "logs" && selected != null && <LogsTab agvId={selected} />}
              {tab === "events" && selected != null && <EventsTab agvId={selected} />}
              {tab === "library" && <LibraryTab />}
            </>
          )}
        </div>
      </Card>
    </div>
  );
}
