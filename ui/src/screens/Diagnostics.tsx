// Diagnostics v1 (P2.4): health checklist + self-test, active faults with the library's cause and fix steps,
// AGV log viewer with export, event history, and the searchable fault-code library.
import { CircleAlert, CircleCheck, CircleHelp, Clock, Download, Play, RefreshCw, Search, TriangleAlert } from "lucide-react";
import { useState } from "react";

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
import { cn } from "../lib/utils";
import { statusLook } from "../status";
import { toast, useUi } from "../store";
import {
  filenameFromDisposition,
  filterFaults,
  filterLogs,
  formatUptime,
  HEALTH_STALE_S,
  LOG_WINDOWS,
  windowSince,
  worstLevel,
  type HealthLevel,
  type LogWindow,
} from "./diagnosticsLogic";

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

const field = "h-9 rounded-md border border-border bg-panel-2 px-2 text-sm text-fg outline-none focus:border-st-idle";

function time(ts: number): string {
  return new Date(ts * 1000).toLocaleTimeString();
}

function dateTime(ts: number): string {
  return new Date(ts * 1000).toLocaleString();
}

// ------------------------------------------------------------------ health

function HealthChecks({ report }: { report: HealthReportOut }) {
  const checks = report.checks ?? [];
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-5 gap-2 text-sm">
        {[
          ["CPU", `${Math.round(report.cpu_pct ?? 0)} %`],
          ["Temperature", `${Math.round(report.cpu_temp_c ?? 0)} °C`],
          ["Memory", `${Math.round(report.mem_pct ?? 0)} %`],
          ["Disk", `${Math.round(report.disk_pct ?? 0)} %`],
          ["Uptime", formatUptime(report.uptime_s)],
        ].map(([k, v]) => (
          <div key={k} className="rounded-md bg-panel-2 px-3 py-2">
            <div className="text-xs text-muted">{k}</div>
            <div className="font-mono">{v}</div>
          </div>
        ))}
      </div>
      <ul className="divide-y divide-border rounded-md border border-border">
        {checks.map((c) => {
          const look = LEVEL_LOOK[c.level];
          const Icon = look.icon;
          return (
            <li key={c.name} className="flex items-center gap-3 px-3 py-2 text-sm">
              <Icon className={cn("h-5 w-5 shrink-0", look.cls)} aria-label={look.label} />
              <span className="w-40 font-medium">{c.name.replace(/_/g, " ")}</span>
              <span className={cn("grow", c.level === "ok" ? "text-muted" : look.cls)}>{c.message}</span>
              {c.value != null && (
                <span className="font-mono text-xs text-muted">{Number.isInteger(c.value) ? c.value : c.value.toFixed(1)}</span>
              )}
            </li>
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
  return (
    <div className="space-y-4">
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
      {selfTest && (
        <Card>
          <CardHeader>
            <CardTitle>Self-test result {time(selfTest.at)}</CardTitle>
            <span className={cn("text-sm font-semibold", LEVEL_LOOK[worstLevel(selfTest.report.checks ?? [])].cls)}>
              {LEVEL_LOOK[worstLevel(selfTest.report.checks ?? [])].label}
            </span>
          </CardHeader>
          <CardContent>
            <HealthChecks report={selfTest.report} />
          </CardContent>
        </Card>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ faults

function FaultCard({ info, code, source, message }: { info: FaultInfo | null | undefined; code: string; source?: string; message?: string }) {
  return (
    <div className="rounded-lg border border-border bg-panel p-3">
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
          <ol className="mt-2 list-decimal space-y-0.5 pl-5 text-sm">
            {(info.fix ?? []).map((step) => (
              <li key={step}>{step}</li>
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
      <p className="flex items-center gap-2 text-sm text-st-running">
        <CircleCheck className="h-5 w-5" aria-hidden /> No active faults.
      </p>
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
              className={cn("flex w-full items-center gap-2 rounded-md border px-2 py-2 text-left text-sm", a.agv_id === selected ? "border-st-idle bg-st-idle/10" : "border-border")}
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
    <div className="grid h-full min-h-0 grid-cols-[16rem_1fr] gap-3 p-3">
      <AgvPicker />
      <Card className="flex min-h-0 flex-col">
        <div className="flex items-center gap-1 border-b border-border px-3 py-2" role="tablist">
          {TABS.map((t) => (
            <Button key={t.id} size="sm" role="tab" aria-selected={tab === t.id} variant={tab === t.id ? "primary" : "ghost"} onClick={() => setTab(t.id)}>
              {t.label}
            </Button>
          ))}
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
