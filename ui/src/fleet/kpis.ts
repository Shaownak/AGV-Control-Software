// Fleet KPIs for the Fleet Overview strip, derived in the UI from telemetry (no backend contract change):
// counts by state, a rolling history for the sparklines, fleet uptime since this station started, battery
// time estimates per AGV, and missions completed today from the event log. See progress.md follow-ups for
// server-side KPIs.
import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { create } from "zustand";

import { api } from "../api/client";
import type { EventRecord } from "../api/types";
import { useTelemetry, type AgvLive } from "../api/telemetry";

export const KPI_SAMPLE_MS = 10_000;
export const KPI_HISTORY = 36; // 6 minutes of 10 s samples
export const BATTERY_SAMPLE_MS = 15_000;
const BATTERY_WINDOW_MS = 10 * 60_000;
const BATTERY_MIN_SPAN_MS = 60_000;

export interface FleetCounts {
  total: number;
  online: number;
  running: number;
  charging: number;
  fault: number;
  idle: number;
}

export function countFleet(agvs: Record<number, AgvLive>): FleetCounts {
  const c: FleetCounts = { total: 0, online: 0, running: 0, charging: 0, fault: 0, idle: 0 };
  for (const a of Object.values(agvs)) {
    c.total++;
    if (!a.online) continue;
    c.online++;
    const s = a.status?.state;
    if (s === "RUNNING_MISSION" || s === "MANUAL") c.running++;
    else if (s === "CHARGING" || a.status?.battery?.charging) c.charging++;
    else if (s === "FAULT" || s === "ESTOP") c.fault++;
    else c.idle++;
  }
  return c;
}

/** Counts as a string key so components re-render only when a count changes. */
export function useFleetCounts(): FleetCounts {
  const key = useTelemetry((s) => {
    const c = countFleet(s.agvs);
    return `${c.total}|${c.online}|${c.running}|${c.charging}|${c.fault}|${c.idle}`;
  });
  const [total, online, running, charging, fault, idle] = key.split("|").map(Number) as [number, number, number, number, number, number];
  return { total, online, running, charging, fault, idle };
}

interface Sample {
  t: number;
  pct: number;
}

interface KpiHistoryState {
  online: number[];
  running: number[];
  charging: number[];
  fault: number[];
  /** AGV-seconds online and fault-free / AGV-seconds observed, since this station started. */
  upSeconds: number;
  seenSeconds: number;
  battery: Record<number, Sample[]>;
  push: (c: FleetCounts, dtS: number) => void;
  pushBattery: (agvs: Record<number, AgvLive>, now: number) => void;
}

const tail = (arr: number[], v: number) => [...arr, v].slice(-KPI_HISTORY);

export const useKpiHistory = create<KpiHistoryState>()((set) => ({
  online: [],
  running: [],
  charging: [],
  fault: [],
  upSeconds: 0,
  seenSeconds: 0,
  battery: {},
  push: (c, dtS) =>
    set((s) => ({
      online: tail(s.online, c.online),
      running: tail(s.running, c.running),
      charging: tail(s.charging, c.charging),
      fault: tail(s.fault, c.fault),
      upSeconds: s.upSeconds + (c.online - c.fault) * dtS,
      seenSeconds: s.seenSeconds + c.total * dtS,
    })),
  pushBattery: (agvs, now) =>
    set((s) => {
      const battery: Record<number, Sample[]> = { ...s.battery };
      for (const a of Object.values(agvs)) {
        const pct = a.status?.battery?.pct;
        if (!a.online || pct === undefined) continue;
        battery[a.agv_id] = [...(battery[a.agv_id] ?? []), { t: now, pct }].filter((x) => now - x.t <= BATTERY_WINDOW_MS);
      }
      return { battery };
    }),
}));

/** Minutes until empty (discharging) or full (charging) from a linear fit of recent samples; null if unknown. */
export function estimateMinutes(samples: readonly Sample[], charging: boolean): number | null {
  if (samples.length < 2) return null;
  const first = samples[0];
  const last = samples[samples.length - 1];
  if (!first || !last || last.t - first.t < BATTERY_MIN_SPAN_MS) return null;
  const n = samples.length;
  const mt = samples.reduce((a, s) => a + s.t, 0) / n;
  const mp = samples.reduce((a, s) => a + s.pct, 0) / n;
  let num = 0;
  let den = 0;
  for (const s of samples) {
    num += (s.t - mt) * (s.pct - mp);
    den += (s.t - mt) ** 2;
  }
  if (den === 0) return null;
  const perMin = (num / den) * 60_000;
  if (charging) return perMin > 0.01 ? (100 - last.pct) / perMin : null;
  return perMin < -0.01 ? last.pct / -perMin : null;
}

export function formatMinutes(min: number | null): string {
  if (min == null || !Number.isFinite(min)) return "";
  if (min < 60) return `${Math.max(1, Math.round(min))} min`;
  return `${Math.floor(min / 60)} h ${String(Math.round(min % 60)).padStart(2, "0")}`;
}

/** Starts the KPI and battery samplers (call once, in the shell). */
export function useFleetSamplers(): void {
  useEffect(() => {
    let last = Date.now();
    const sample = () => {
      const now = Date.now();
      useKpiHistory.getState().push(countFleet(useTelemetry.getState().agvs), (now - last) / 1000);
      last = now;
    };
    const battery = () => useKpiHistory.getState().pushBattery(useTelemetry.getState().agvs, Date.now());
    const first = setTimeout(() => {
      sample();
      battery();
    }, 1500);
    const a = setInterval(sample, KPI_SAMPLE_MS);
    const b = setInterval(battery, BATTERY_SAMPLE_MS);
    return () => {
      clearTimeout(first);
      clearInterval(a);
      clearInterval(b);
    };
  }, []);
}

export function startOfToday(now = new Date()): number {
  const d = new Date(now);
  d.setHours(0, 0, 0, 0);
  return d.getTime() / 1000;
}

/** Missions that ran to completion today (state events "mission complete" in the PC's event log). */
export function useMissionsToday(): number | null {
  const q = useQuery({
    queryKey: ["kpi", "missions-today"],
    queryFn: ({ signal }) => api<EventRecord[]>(`/events?since=${startOfToday()}&kind=state&limit=1000`, { signal }),
    refetchInterval: 30_000,
  });
  if (!q.data) return null;
  return q.data.filter((e) => /mission complete/i.test(e.message)).length;
}
