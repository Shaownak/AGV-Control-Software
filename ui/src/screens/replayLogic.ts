// Pure helpers of the Replay screen (P4.2): where every AGV was at a replay time, from its uploaded track.
// Unit-tested in replayLogic.test.ts.
import type { AgvState } from "../generated/fleet_api";

export interface TrackPoint {
  t: number;
  x: number;
  y: number;
  theta: number;
  state: string;
  speed_m_s: number;
  battery_pct: number;
  map_id: string;
  mission_id: string;
  step: number;
}

export interface Track {
  agv_id: number;
  name: string;
  points: TrackPoint[];
}

/** One AGV at the replay time (what the map draws). */
export interface ReplayAgv {
  agv_id: number;
  name: string;
  x: number;
  y: number;
  theta: number;
  state: AgvState;
  speed_m_s: number;
  battery_pct: number;
  map_id: string;
  mission_id: string;
  step: number;
  /** Track up to the replay time (for the trail), at most TRAIL_POINTS. */
  trail: [number, number][];
}

/** Samples further apart than this are not interpolated: the AGV is shown where it was last seen. The AGV samples
 * every 1 s while moving and every 10 s while standing (agent journal_track_*). */
export const MAX_INTERP_GAP_S = 12;
/** An AGV whose last sample is older than this at the replay time is not shown (switched off, out of range). */
export const MAX_HOLD_S = 60;
export const TRAIL_POINTS = 120;

export type ReplayWindow = "15m" | "1h" | "4h" | "8h" | "24h";
export const REPLAY_WINDOWS: { id: ReplayWindow; label: string; seconds: number }[] = [
  { id: "15m", label: "15 min", seconds: 15 * 60 },
  { id: "1h", label: "1 hour", seconds: 3600 },
  { id: "4h", label: "4 hours", seconds: 4 * 3600 },
  { id: "8h", label: "8 hours", seconds: 8 * 3600 },
  { id: "24h", label: "24 hours", seconds: 24 * 3600 },
];
export const SPEEDS = [1, 10, 60, 300] as const;

/** Index of the last point with t <= time (-1 if none). Points are sorted by t. */
export function lastIndexAtOrBefore(points: readonly TrackPoint[], time: number): number {
  let lo = 0;
  let hi = points.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if ((points[mid]?.t ?? Infinity) <= time) {
      found = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  return found;
}

function lerpAngle(a: number, b: number, f: number): number {
  const d = Math.atan2(Math.sin(b - a), Math.cos(b - a));
  return a + d * f;
}

/** The AGV at `time`: interpolated between neighbouring samples, null before its first sample or after it went
 * silent for more than MAX_HOLD_S. State, battery and mission come from the last sample. */
export function agvAt(track: Track, time: number): ReplayAgv | null {
  const pts = track.points;
  const i = lastIndexAtOrBefore(pts, time);
  const a = pts[i];
  if (!a) return null;
  const b = pts[i + 1];
  if (!b && time - a.t > MAX_HOLD_S) return null;
  let x = a.x;
  let y = a.y;
  let theta = a.theta;
  if (b && b.t - a.t <= MAX_INTERP_GAP_S && b.t > a.t) {
    const f = (time - a.t) / (b.t - a.t);
    x = a.x + (b.x - a.x) * f;
    y = a.y + (b.y - a.y) * f;
    theta = lerpAngle(a.theta, b.theta, f);
  }
  const from = Math.max(0, i - TRAIL_POINTS + 1);
  const trail: [number, number][] = pts.slice(from, i + 1).map((p) => [p.x, p.y]);
  trail.push([x, y]);
  return {
    agv_id: track.agv_id,
    name: track.name,
    x,
    y,
    theta,
    state: a.state as AgvState,
    speed_m_s: a.speed_m_s,
    battery_pct: a.battery_pct,
    map_id: a.map_id,
    mission_id: a.mission_id,
    step: a.step,
    trail,
  };
}

export function frameAt(tracks: readonly Track[], time: number): ReplayAgv[] {
  return tracks.map((t) => agvAt(t, time)).filter((a): a is ReplayAgv => a !== null);
}

/** Next replay time after `elapsedMs` of wall time at `speed`x; stops at `until`. */
export function advance(time: number, elapsedMs: number, speed: number, until: number): number {
  return Math.min(until, time + (elapsedMs / 1000) * speed);
}

/** Events within `aroundS` seconds before the replay time, newest first. */
export function recentEvents<E extends { ts: number }>(events: readonly E[], time: number, aroundS = 120): E[] {
  return events.filter((e) => e.ts <= time && e.ts >= time - aroundS).sort((a, b) => b.ts - a.ts);
}

/** Map most AGVs are on at the replay time ("" = none). */
export function dominantMap(agvs: readonly Pick<ReplayAgv, "map_id">[]): string {
  const counts = new Map<string, number>();
  for (const a of agvs) if (a.map_id) counts.set(a.map_id, (counts.get(a.map_id) ?? 0) + 1);
  return [...counts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? "";
}

/** "HH:MM:SS" (local) of a Unix time. */
export function clock(ts: number): string {
  return new Date(ts * 1000).toLocaleTimeString([], { hour12: false });
}

/** Value of an <input type="datetime-local"> for a Unix time (local), and back. */
export function toLocalInput(ts: number): string {
  const d = new Date(ts * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function fromLocalInput(value: string): number | null {
  const ms = new Date(value).getTime();
  return Number.isFinite(ms) ? ms / 1000 : null;
}

/** Wall clock in Unix seconds (event handlers: window presets). */
export function nowSeconds(): number {
  return Date.now() / 1000;
}

/** Same clock as requestAnimationFrame timestamps. */
export function frameClockMs(): number {
  return performance.now();
}
