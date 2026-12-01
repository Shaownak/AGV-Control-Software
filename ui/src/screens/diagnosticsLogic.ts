// Pure helpers of the Diagnostics screen (unit-tested in diagnosticsLogic.test.ts).
import type { FaultInfo, HealthCheckOut, LogRecordOut } from "../api/types";

export type HealthLevel = "ok" | "warn" | "error" | "stale";
const LEVEL_RANK: Record<HealthLevel, number> = { ok: 0, stale: 1, warn: 2, error: 3 };

/** Worst level of a set of health checks ("ok" when there are none). */
export function worstLevel(checks: readonly Pick<HealthCheckOut, "level">[]): HealthLevel {
  let worst: HealthLevel = "ok";
  for (const c of checks) {
    const lvl = c.level;
    if (LEVEL_RANK[lvl] > LEVEL_RANK[worst]) worst = lvl;
  }
  return worst;
}

export const HEALTH_STALE_S = 3;

export type LogWindow = "15m" | "1h" | "6h" | "24h";
export const LOG_WINDOWS: { id: LogWindow; label: string; seconds: number }[] = [
  { id: "15m", label: "15 min", seconds: 15 * 60 },
  { id: "1h", label: "1 hour", seconds: 3600 },
  { id: "6h", label: "6 hours", seconds: 6 * 3600 },
  { id: "24h", label: "24 hours", seconds: 24 * 3600 },
];

/** Unix seconds for the start of a log window. */
export function windowSince(w: LogWindow, nowMs: number): number {
  const s = LOG_WINDOWS.find((x) => x.id === w)?.seconds ?? 3600;
  return nowMs / 1000 - s;
}

/** Case-insensitive text filter over message and source; newest first. */
export function filterLogs(records: readonly LogRecordOut[], text: string): LogRecordOut[] {
  const q = text.trim().toLowerCase();
  const hit = q ? records.filter((r) => r.message.toLowerCase().includes(q) || r.source.toLowerCase().includes(q)) : [...records];
  return hit.sort((a, b) => b.stamp - a.stamp);
}

/** Fault library search by code, title or cause, optionally limited to one category. */
export function filterFaults(faults: readonly FaultInfo[], text: string, category: string): FaultInfo[] {
  const q = text.trim().toLowerCase();
  return faults.filter(
    (f) =>
      (category === "" || f.category === category) &&
      (q === "" || f.code.toLowerCase().includes(q) || f.title.toLowerCase().includes(q) || f.cause.toLowerCase().includes(q)),
  );
}

/** File name from a Content-Disposition header, with a fallback. */
export function filenameFromDisposition(header: string | null, fallback: string): string {
  const m = header ? /filename="?([^";]+)"?/i.exec(header) : null;
  return m?.[1] ?? fallback;
}

export function formatUptime(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds)) return "–";
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (d > 0) return `${d} d ${h} h`;
  if (h > 0) return `${h} h ${m} min`;
  return `${m} min`;
}

/** Overall health score 0..100 from the checks (ok 100, warn 60, stale 40, error 0); null without checks. Pure. */
export function healthScore(checks: readonly { level: HealthLevel }[]): number | null {
  if (!checks.length) return null;
  const pts: Record<HealthLevel, number> = { ok: 100, warn: 60, stale: 40, error: 0 };
  const avg = checks.reduce((a, c) => a + pts[c.level], 0) / checks.length;
  // Any error caps the score: one broken component is never "mostly healthy".
  return Math.round(checks.some((c) => c.level === "error") ? Math.min(avg, 45) : avg);
}
