// Replay (P4.2): play back a recorded time window on the map. Tracks come from the AGV journals, which the AGVs
// record also while the PC is off and upload once it is back, so a window can include time without a PC.
import { CloudDownload, History, Pause, Play, RotateCcw, SkipBack } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useJournalSync, useReplay, useRouteGraphForMap } from "../api/queries";
import { useTelemetry } from "../api/telemetry";
import type { ReplayEventOut } from "../api/types";
import { StatusBadge } from "../components/StatusBadge";
import { Button } from "../components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "../components/ui/state";
import { Slider } from "../components/ui/slider";
import { useNow } from "../hooks";
import { FleetMap } from "../map/FleetMap";
import { cn, formatAge } from "../lib/utils";
import { statusLook } from "../status";
import {
  advance,
  frameClockMs,
  clock,
  frameAt,
  fromLocalInput,
  nowSeconds,
  recentEvents,
  REPLAY_WINDOWS,
  SPEEDS,
  toLocalInput,
  type ReplayWindow,
  type Track,
} from "./replayLogic";

const field = "h-9 rounded-md border border-border bg-panel-2 px-2 text-sm text-fg outline-none focus:border-fg/45";
const UI_REFRESH_MS = 100; // labels / slider follow the replay at 10 Hz; the map draws every frame

export function Replay() {
  const [from, setFrom] = useState(() => toLocalInput(nowSeconds() - 3600));
  const [to, setTo] = useState(() => toLocalInput(nowSeconds()));
  const [win, setWin] = useState<{ since: number; until: number } | null>(null);
  const data = useReplay(win?.since ?? null, win?.until ?? null);
  // The site's route graph under the tracks (also what the factory floor is built around).
  const mainMap = useTelemetry((st) => Object.values(st.agvs).find((a) => a.status?.map_id)?.status?.map_id ?? null);
  const graph = useRouteGraphForMap(mainMap);
  const tracks: Track[] = useMemo(
    () => (data.data?.tracks ?? []).map((t) => ({ agv_id: t.agv_id, name: t.name, points: t.points ?? [] })),
    [data.data],
  );
  const thinned = data.data?.tracks?.some((t) => t.thinned) ?? false;
  const events: ReplayEventOut[] = useMemo(() => data.data?.events ?? [], [data.data]);

  const timeRef = useRef(0);
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<number>(10);

  const load = (since: number, until: number) => {
    setPlaying(false);
    setWin({ since, until });
    timeRef.current = since;
    setTime(since);
  };
  const loadPreset = (id: ReplayWindow) => {
    const now = nowSeconds();
    const s = REPLAY_WINDOWS.find((w) => w.id === id)?.seconds ?? 3600;
    setFrom(toLocalInput(now - s));
    setTo(toLocalInput(now));
    load(now - s, now);
  };
  const loadCustom = () => {
    const since = fromLocalInput(from);
    const until = fromLocalInput(to);
    if (since != null && until != null && until > since) load(since, until);
  };

  // Playback: advance the replay clock every animation frame; React state only at UI_REFRESH_MS.
  useEffect(() => {
    if (!playing || !win) return;
    let raf = 0;
    let last = frameClockMs();
    let lastUi = 0;
    const tick = (nowMs: number) => {
      timeRef.current = advance(timeRef.current, nowMs - last, speed, win.until);
      last = nowMs;
      if (nowMs - lastUi >= UI_REFRESH_MS || timeRef.current >= win.until) {
        lastUi = nowMs;
        setTime(timeRef.current);
      }
      if (timeRef.current >= win.until) setPlaying(false);
      else raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, speed, win]);

  const seek = (t: number) => {
    timeRef.current = t;
    setTime(t);
  };
  const frame = useCallback(() => frameAt(tracks, timeRef.current), [tracks]);
  const agvsNow = useMemo(() => frameAt(tracks, time), [tracks, time]);
  const recent = useMemo(() => recentEvents(events, time), [events, time]);
  const pointCount = tracks.reduce((n, t) => n + t.points.length, 0);

  return (
    <div className="flex h-full min-h-0 flex-col gap-3 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <History className="h-5 w-5 text-muted" aria-hidden />
        {REPLAY_WINDOWS.map((w) => (
          <Button key={w.id} size="sm" onClick={() => loadPreset(w.id)}>
            Last {w.label}
          </Button>
        ))}
        <label className="ml-2 flex items-center gap-1 text-sm text-muted">
          From
          <input type="datetime-local" className={field} value={from} onChange={(e) => setFrom(e.target.value)} />
        </label>
        <label className="flex items-center gap-1 text-sm text-muted">
          to
          <input type="datetime-local" className={field} value={to} onChange={(e) => setTo(e.target.value)} />
        </label>
        <Button size="sm" variant="primary" onClick={loadCustom}>
          <CloudDownload className="h-4 w-4" aria-hidden /> Load
        </Button>
      </div>

      <div className="flex min-h-0 grow gap-3">
        <div className="flex min-w-0 grow flex-col gap-2">
          <FleetMap className="min-h-0 grow" replay={frame} toolbar={false} graph={graph.data ?? null} />
          <div className="flex items-center gap-3 rounded-lg border border-border bg-panel px-3 py-2">
            <Button size="icon" aria-label="Back to start" disabled={!win} onClick={() => win && seek(win.since)}>
              <SkipBack className="h-4 w-4" />
            </Button>
            <Button size="icon" variant="primary" aria-label={playing ? "Pause" : "Play"} disabled={!win || !pointCount} onClick={() => {
              if (win && timeRef.current >= win.until) seek(win.since);
              setPlaying((p) => !p);
            }}>
              {playing ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
            </Button>
            <span className="min-w-20 whitespace-nowrap font-mono text-sm tabular-nums" aria-live="off">{win ? clock(time) : "--:--:--"}</span>
            <Slider
              className="grow"
              label="Replay time"
              value={time}
              min={win?.since ?? 0}
              max={win?.until ?? 1}
              step={1}
              disabled={!win}
              onChange={seek}
            />
            <select className={field} aria-label="Playback speed" value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>
              {SPEEDS.map((s) => (
                <option key={s} value={s}>
                  {s}×
                </option>
              ))}
            </select>
          </div>
          <div className="text-xs text-muted">
            {!win && "Pick a time window. Tracks are recorded on the AGVs (also while the PC is off) and uploaded when they are online."}
            {data.isLoading && <LoadingState label="Loading the recorded window…" className="justify-start p-0" />}
            {data.error ? <ErrorState error={data.error} what="the replay" onRetry={() => void data.refetch()} /> : null}
            {data.data && tracks.length === 0 && events.length === 0 && (
              <EmptyState
                title="Nothing recorded in this window."
                hint="AGVs record while switched on; their records reach the PC once they are online (see Upload below)."
              />
            )}
            {data.data && `${tracks.length} AGVs, ${pointCount} track points, ${events.length} events${data.data.events_truncated ? " (events truncated)" : ""}${thinned ? "; long window thinned" : ""}.`}
          </div>
        </div>

        <aside className="flex w-96 shrink-0 flex-col gap-3 overflow-y-auto" aria-label="Replay details">
          <Card>
            <CardHeader>
              <CardTitle>AGVs at {win ? clock(time) : "—"}</CardTitle>
            </CardHeader>
            <CardContent>
              {agvsNow.length === 0 ? (
                <p className="text-sm text-muted">No AGV recorded at this time.</p>
              ) : (
                <ul className="space-y-2">
                  {agvsNow.map((a) => (
                    <li key={a.agv_id} className="flex flex-wrap items-center gap-2 text-sm">
                      <span className="w-20 font-medium">{a.name}</span>
                      <StatusBadge look={statusLook(a.state, true, false)} />
                      <span className="font-mono text-xs text-muted">{a.speed_m_s.toFixed(2)} m/s</span>
                      <span className="font-mono text-xs text-muted">{Math.round(a.battery_pct)} %</span>
                      {a.mission_id && <span className="text-xs text-muted">{a.mission_id} step {a.step + 1}</span>}
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Events (last 2 min)</CardTitle>
            </CardHeader>
            <CardContent>
              {recent.length === 0 ? (
                <p className="text-sm text-muted">None.</p>
              ) : (
                <ul className="space-y-1 text-sm">
                  {recent.map((e, i) => (
                    <li key={`${e.ts}-${e.agv_id}-${i}`}>
                      <button type="button" className="w-full text-left hover:text-st-idle" onClick={() => seek(e.ts)}>
                        <span className="font-mono text-xs text-muted">{clock(e.ts)}</span>{" "}
                        <span className="font-medium">AGV {e.agv_id}</span> <span className="text-muted">{e.kind}:</span> {e.message}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
          <UploadStatus />
        </aside>
      </div>
    </div>
  );
}

function UploadStatus() {
  const sync = useJournalSync();
  const nowMs = useNow(1000);
  const rows = sync.data ?? [];
  return (
    <Card>
      <CardHeader>
        <CardTitle>Upload from the AGVs</CardTitle>
        <RotateCcw className={cn("h-4 w-4 text-muted", sync.isFetching && "animate-spin")} aria-hidden />
      </CardHeader>
      <CardContent>
        {rows.length === 0 ? (
          <p className="text-sm text-muted">No AGV journal uploaded yet.</p>
        ) : (
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-muted">
              <tr>
                <th className="font-normal">AGV</th>
                <th className="font-normal">Last upload</th>
                <th className="font-normal">Behind</th>
                <th className="font-normal">Lost</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.agv_id}>
                  <td>
                    {r.agv_id} {!r.online && <span className="text-xs text-st-offline">offline</span>}
                  </td>
                  <td className="font-mono text-xs">{r.synced_at ? formatAge(nowMs / 1000 - r.synced_at) : "never"}</td>
                  <td className={cn("font-mono text-xs", r.behind > 0 && "text-st-warning")}>{r.behind}</td>
                  <td className={cn("font-mono text-xs", r.lost_records > 0 && "text-st-fault")}>{r.lost_records}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </CardContent>
    </Card>
  );
}
