import { describe, expect, it } from "vitest";

import {
  advance,
  agvAt,
  dominantMap,
  frameAt,
  fromLocalInput,
  lastIndexAtOrBefore,
  MAX_HOLD_S,
  recentEvents,
  toLocalInput,
  type Track,
  type TrackPoint,
} from "./replayLogic";

function pt(t: number, x: number, extra: Partial<TrackPoint> = {}): TrackPoint {
  return { t, x, y: 0, theta: 0, state: "RUNNING_MISSION", speed_m_s: 0.5, battery_pct: 80, map_id: "hall", mission_id: "m", step: 1, ...extra };
}

const track: Track = { agv_id: 1, name: "AGV-01", points: [pt(100, 0), pt(101, 0.5), pt(102, 1), pt(130, 1, { state: "IDLE" })] };

describe("replay logic", () => {
  it("finds the last sample at or before a time", () => {
    expect(lastIndexAtOrBefore(track.points, 99)).toBe(-1);
    expect(lastIndexAtOrBefore(track.points, 101)).toBe(1);
    expect(lastIndexAtOrBefore(track.points, 101.5)).toBe(1);
    expect(lastIndexAtOrBefore(track.points, 500)).toBe(3);
  });

  it("interpolates close samples and holds over gaps", () => {
    expect(agvAt(track, 99)).toBeNull();
    expect(agvAt(track, 100.5)?.x).toBeCloseTo(0.25);
    const held = agvAt(track, 115); // 28 s gap: shown where last seen, not halfway
    expect(held?.x).toBe(1);
    expect(held?.state).toBe("RUNNING_MISSION");
    expect(agvAt(track, 131)?.state).toBe("IDLE");
    expect(agvAt(track, 130 + MAX_HOLD_S + 1)).toBeNull(); // silent too long
    expect(agvAt(track, 101.5)?.trail.at(-1)).toEqual([0.75, 0]);
  });

  it("interpolates headings the short way round", () => {
    const t: Track = { agv_id: 2, name: "b", points: [pt(0, 0, { theta: 3.0 }), pt(1, 0, { theta: -3.0 })] };
    const th = agvAt(t, 0.5)?.theta ?? 0;
    expect(Math.abs(Math.abs(th) - Math.PI)).toBeLessThan(0.2);
  });

  it("builds frames, advances time and picks events and the map", () => {
    const other: Track = { agv_id: 3, name: "c", points: [pt(200, 5, { map_id: "yard" })] };
    expect(frameAt([track, other], 101).map((a) => a.agv_id)).toEqual([1]);
    expect(dominantMap(frameAt([track, other], 201))).toBe("yard");
    expect(advance(100, 500, 60, 1000)).toBe(130);
    expect(advance(990, 1000, 60, 1000)).toBe(1000);
    const ev = [{ ts: 10 }, { ts: 95 }, { ts: 99 }, { ts: 120 }];
    expect(recentEvents(ev, 100, 10).map((e) => e.ts)).toEqual([99, 95]);
  });

  it("round-trips datetime-local values", () => {
    const ts = new Date(2026, 10, 30, 14, 5).getTime() / 1000;
    expect(toLocalInput(ts)).toBe("2026-11-30T14:05");
    expect(fromLocalInput("2026-11-30T14:05")).toBe(ts);
    expect(fromLocalInput("nonsense")).toBeNull();
  });
});
