// Live fleet state fed by /ws/telemetry. The reducer is pure (tested in telemetry.test.ts); staleness is
// computed from local receive times so the UI shows stale data even when no message arrives at all.
import { useMemo } from "react";
import { create } from "zustand";

import { wsBase } from "../lib/config";
import type {
  AgvInfo,
  AgvStatus,
  AgvView,
  AlarmMsg,
  DetectionsMsg,
  EventMsg,
  PathMsg,
  ScanMsg,
  SonarMsg,
  TelemetryConfig,
  TelemetryMessage,
} from "./types";

export const MAX_EVENTS = 200;
/** Frames are applied to the store in batches at most this often (ms). The backend sends one frame per AGV per tick
 * (10 AGVs at 10 Hz = 100 frames/s); one store update per batch keeps React at ~10 renders/s instead of 100. */
export const FLUSH_MS = 50;
const RECONNECT_MIN_MS = 500;
const RECONNECT_MAX_MS = 5000;
/** Driven path while mapping: one point per 5 cm, the oldest dropped after about 500 m. */
const TRAIL_STEP_M = 0.05;
const MAX_TRAIL = 10_000;
const DEFAULT_CONFIG: TelemetryConfig = {
  telemetry_hz: 10,
  stale_after_s: 1,
  offline_timeout_s: 3,
  user: "",
  role: "operator",
};

export interface AgvLive {
  agv_id: number;
  name: string;
  online: boolean;
  info: AgvInfo | null;
  status: AgvStatus | null;
  /** Local receive time of the last status (ms, Date.now()), 0 = never. */
  rx: number;
}

export type ConnectionState = "idle" | "connecting" | "open" | "closed";

export interface TelemetryData {
  agvs: Record<number, AgvLive>;
  scans: Record<number, ScanMsg>;
  /** Latest sonar ranges per AGV (stream "sonar:<id>", subscribed by Manual Drive). */
  sonars: Record<number, SonarMsg>;
  paths: Record<number, PathMsg>;
  /** Where an AGV has driven since it started mapping (map frame); gone when mapping ends. */
  trails: Record<number, [number, number][]>;
  /** Latest detections by "agvId:camera", with the local receive time (ms) for staleness. */
  detections: Record<string, { msg: DetectionsMsg; rx: number }>;
  /** Active alarms by "agvId:code". */
  alarms: Record<string, AlarmMsg>;
  events: EventMsg[];
  config: TelemetryConfig;
  dropped: number;
  /** Increments on every alarm message so queries can refetch. */
  alarmSeq: number;
}

export const emptyTelemetry = (): TelemetryData => ({
  agvs: {},
  scans: {},
  sonars: {},
  paths: {},
  trails: {},
  detections: {},
  alarms: {},
  events: [],
  config: DEFAULT_CONFIG,
  dropped: 0,
  alarmSeq: 0,
});

function fromView(v: AgvView, now: number): AgvLive {
  const rx = v.status_age_s == null ? 0 : now - v.status_age_s * 1000;
  return { agv_id: v.agv_id, name: v.name, online: v.online, info: v.info, status: v.status, rx };
}

function ensure(d: TelemetryData, agvId: number): AgvLive {
  return d.agvs[agvId] ?? { agv_id: agvId, name: `AGV-${String(agvId).padStart(2, "0")}`, online: false, info: null, status: null, rx: 0 };
}

function nextTrails(trails: TelemetryData["trails"], agvId: number, st: AgvStatus): TelemetryData["trails"] {
  const old = trails[agvId];
  if (!st.mapping) return old ? Object.fromEntries(Object.entries(trails).filter(([id]) => Number(id) !== agvId)) : trails;
  const p: [number, number] = [st.pose?.x ?? 0, st.pose?.y ?? 0];
  const last = old?.[old.length - 1];
  if (last && Math.hypot(p[0] - last[0], p[1] - last[1]) < TRAIL_STEP_M) return trails;
  return { ...trails, [agvId]: [...(old ?? []).slice(1 - MAX_TRAIL), p] };
}

/** Pure reducer: returns a new state for one message. */
export function applyMessage(d: TelemetryData, msg: TelemetryMessage, now: number): TelemetryData {
  switch (msg.type) {
    case "snapshot": {
      const agvs: Record<number, AgvLive> = {};
      const alarms: Record<string, AlarmMsg> = {};
      for (const v of msg.agvs) {
        agvs[v.agv_id] = fromView(v, now);
        for (const a of v.active_alarms) alarms[`${a.agv_id}:${a.code}`] = a;
      }
      return { ...d, agvs, alarms, config: msg.config };
    }
    case "status": {
      const prev = ensure(d, msg.agv_id);
      const trails = nextTrails(d.trails, msg.agv_id, msg.status);
      return { ...d, trails, agvs: { ...d.agvs, [msg.agv_id]: { ...prev, status: msg.status, rx: now, online: true } } };
    }
    case "online":
    case "offline": {
      const prev = ensure(d, msg.agv_id);
      return { ...d, agvs: { ...d.agvs, [msg.agv_id]: { ...prev, online: msg.type === "online" } } };
    }
    case "alarm": {
      const key = `${msg.alarm.agv_id}:${msg.alarm.code}`;
      // AGVs re-send active alarms every few seconds as a heartbeat: only a real change bumps alarmSeq
      // (which makes the alarm list refetch).
      const known = key in d.alarms;
      if (msg.alarm.active === known) {
        return msg.alarm.active ? { ...d, alarms: { ...d.alarms, [key]: msg.alarm } } : d;
      }
      const alarms = Object.fromEntries(Object.entries(d.alarms).filter(([k]) => k !== key));
      if (msg.alarm.active) alarms[key] = msg.alarm;
      return { ...d, alarms, alarmSeq: d.alarmSeq + 1 };
    }
    case "alarm_ack":
      return { ...d, alarmSeq: d.alarmSeq + 1 };
    case "event": {
      const events = [msg.event, ...d.events].slice(0, MAX_EVENTS);
      return { ...d, events };
    }
    case "scan":
      return { ...d, scans: { ...d.scans, [msg.agv_id]: msg.data } };
    case "sonar":
      return { ...d, sonars: { ...d.sonars, [msg.agv_id]: msg.data } };
    case "path":
      return { ...d, paths: { ...d.paths, [msg.agv_id]: msg.data } };
    case "detections":
      return { ...d, detections: { ...d.detections, [`${msg.agv_id}:${msg.camera}`]: { msg: msg.data, rx: now } } };
    case "dropped":
      return { ...d, dropped: d.dropped + msg.count };
    default:
      // A stream this UI does not know yet (e.g. "health"): ignore it instead of corrupting the state.
      return d;
  }
}

/** Stale = offline, never heard, or no status for longer than stale_after_s. */
export function isStale(agv: AgvLive | undefined, cfg: TelemetryConfig, now: number): boolean {
  if (!agv?.online || agv.rx === 0) return true;
  return now - agv.rx > cfg.stale_after_s * 1000;
}

interface TelemetryStore extends TelemetryData {
  connection: ConnectionState;
  apply: (msg: TelemetryMessage) => void;
  applyMany: (msgs: readonly TelemetryMessage[]) => void;
  setConnection: (c: ConnectionState) => void;
  reset: () => void;
}

export const useTelemetry = create<TelemetryStore>()((set) => ({
  ...emptyTelemetry(),
  connection: "idle",
  apply: (msg) => set((s) => applyMessage(s, msg, Date.now())),
  applyMany: (msgs) =>
    set((s) => {
      const now = Date.now();
      let d: TelemetryData = s;
      for (const m of msgs) d = applyMessage(d, m, now);
      return d;
    }),
  setConnection: (connection) => set({ connection }),
  reset: () => set({ ...emptyTelemetry(), connection: "idle" }),
}));

export interface RosterEntry {
  agv_id: number;
  name: string;
  online: boolean;
}

/** Key of the roster (ids, names, online flags): changes only when one of those changes, not with every status. */
export function rosterKey(agvs: Record<number, AgvLive>): string {
  return Object.values(agvs)
    .map((a) => `${a.agv_id}:${a.online ? 1 : 0}:${a.name}`)
    .join("|");
}

export function rosterOf(agvs: Record<number, AgvLive>): RosterEntry[] {
  return Object.values(agvs)
    .map((a) => ({ agv_id: a.agv_id, name: a.name, online: a.online }))
    .sort((a, b) => a.agv_id - b.agv_id);
}

/** AGVs sorted by id with name and online flag, for pickers and name lookups. Unlike subscribing to `agvs`, the
 * component re-renders only when the roster changes (10 AGVs at 10 Hz would otherwise re-render it 10 times/s). */
export function useAgvRoster(): RosterEntry[] {
  const key = useTelemetry((s) => rosterKey(s.agvs));
  // Recomputed when the key changes; reads the store directly so the selector itself stays a cheap string.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  return useMemo(() => rosterOf(useTelemetry.getState().agvs), [key]);
}

type Listener = (msg: TelemetryMessage) => void;

/** One WebSocket to /ws/telemetry with automatic reconnect and stream subscriptions. */
export class TelemetrySocket {
  private ws: WebSocket | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private delay = RECONNECT_MIN_MS;
  private streams = new Set<string>();
  private stopped = false;
  private readonly listeners = new Set<Listener>();
  private queue: TelemetryMessage[] = [];
  private flushTimer: ReturnType<typeof setTimeout> | null = null;

  constructor(private readonly token: string) {}

  start(): void {
    this.stopped = false;
    this.open();
  }

  stop(): void {
    this.stopped = true;
    if (this.timer) clearTimeout(this.timer);
    if (this.flushTimer) clearTimeout(this.flushTimer);
    this.flushTimer = null;
    this.queue = [];
    this.ws?.close();
    this.ws = null;
    useTelemetry.getState().setConnection("closed");
  }

  onMessage(l: Listener): () => void {
    this.listeners.add(l);
    return () => this.listeners.delete(l);
  }

  setStreams(streams: string[]): void {
    const next = new Set(streams);
    const added = [...next].filter((s) => !this.streams.has(s));
    const removed = [...this.streams].filter((s) => !next.has(s));
    this.streams = next;
    if (this.ws?.readyState === WebSocket.OPEN) {
      if (added.length) this.ws.send(JSON.stringify({ type: "subscribe", streams: added }));
      if (removed.length) this.ws.send(JSON.stringify({ type: "unsubscribe", streams: removed }));
    }
  }

  /** Apply every queued frame in one store update. */
  flush(): void {
    this.flushTimer = null;
    if (!this.queue.length) return;
    const batch = this.queue;
    this.queue = [];
    useTelemetry.getState().applyMany(batch);
  }

  private open(): void {
    const store = useTelemetry.getState();
    store.setConnection("connecting");
    const ws = new WebSocket(`${wsBase()}/ws/telemetry?token=${encodeURIComponent(this.token)}`);
    this.ws = ws;
    ws.onopen = () => {
      this.delay = RECONNECT_MIN_MS;
      useTelemetry.getState().setConnection("open");
      if (this.streams.size) ws.send(JSON.stringify({ type: "subscribe", streams: [...this.streams] }));
    };
    ws.onmessage = (ev: MessageEvent<string>) => {
      let msg: TelemetryMessage;
      try {
        msg = JSON.parse(ev.data) as TelemetryMessage;
      } catch {
        return;
      }
      this.queue.push(msg);
      // A timer, not requestAnimationFrame: rAF stops in a hidden window and the queue would grow without end.
      this.flushTimer ??= setTimeout(() => this.flush(), FLUSH_MS);
      for (const l of this.listeners) l(msg);
    };
    ws.onclose = () => {
      if (this.ws !== ws) return;
      this.ws = null;
      useTelemetry.getState().setConnection("closed");
      if (!this.stopped) {
        this.timer = setTimeout(() => this.open(), this.delay);
        this.delay = Math.min(RECONNECT_MAX_MS, this.delay * 2);
      }
    };
  }
}
