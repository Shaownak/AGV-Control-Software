import { describe, expect, it } from "vitest";

import { suggestRoutes, type Suggestion } from "./suggestRoutes";

const RES = 0.05;
const FREE = 254;
const UNKNOWN = 205;

/** A map in metres: unexplored, then rectangles painted on it (origin 0,0 at the lower left). */
class Plan {
  readonly w: number;
  readonly h: number;
  readonly px: Uint8Array;
  constructor(wM: number, hM: number) {
    this.w = Math.round(wM / RES);
    this.h = Math.round(hM / RES);
    this.px = new Uint8Array(this.w * this.h).fill(UNKNOWN);
  }
  rect(x0: number, y0: number, x1: number, y1: number, v: number): this {
    for (let r = Math.round(y0 / RES); r < Math.round(y1 / RES); r++)
      for (let c = Math.round(x0 / RES); c < Math.round(x1 / RES); c++) this.px[(this.h - 1 - r) * this.w + c] = v;
    return this;
  }
  room(x0: number, y0: number, x1: number, y1: number): this {
    return this.rect(x0 - 0.1, y0 - 0.1, x1 + 0.1, y1 + 0.1, 0).rect(x0, y0, x1, y1, FREE);
  }
  suggest(vehicleWidthM = 0.3, seeds: [number, number][] = []): Suggestion {
    const rgba = new Uint8ClampedArray(this.px.length * 4);
    this.px.forEach((v, i) => rgba.fill(v, i * 4, i * 4 + 3));
    const meta = { map_id: "m", version: 1, resolution_m: RES, origin: { x: 0, y: 0 }, width: this.w, height: this.h };
    return suggestRoutes({ rgba, width: this.w, height: this.h, meta, vehicleWidthM, seeds });
  }
  /** Distance from a point to the nearest cell that is not free (brute force, independent of the code under test). */
  gap(x: number, y: number): number {
    let best = Infinity;
    for (let r = 0; r < this.h; r++)
      for (let c = 0; c < this.w; c++) {
        if (this.px[r * this.w + c] === FREE) continue;
        const cx = Math.max(c * RES, Math.min(x, (c + 1) * RES));
        const cy = Math.max((this.h - 1 - r) * RES, Math.min(y, (this.h - r) * RES));
        best = Math.min(best, Math.hypot(x - cx, y - cy));
      }
    return best;
  }
}

/** Checks what every suggestion must fulfil and returns it: one connected graph, every lane clear of obstacles. */
function good(p: Plan, s: Suggestion) {
  if (!s.ok) throw new Error(s.reason);
  const at = new Map(s.nodes.map((n) => [n.id, n]));
  const seen = new Set([s.nodes[0]?.id ?? ""]);
  for (let grew = true; grew; ) {
    grew = false;
    for (const l of s.lanes)
      if (seen.has(l.from) !== seen.has(l.to)) {
        seen.add(l.from).add(l.to);
        grew = true;
      }
  }
  expect(seen.size).toBe(s.nodes.length);
  let least = Infinity;
  for (const l of s.lanes) {
    const a = at.get(l.from);
    const b = at.get(l.to);
    if (!a || !b) throw new Error(`lane ${l.id} has no node`);
    expect(l.from).not.toBe(l.to);
    for (let k = 0; k <= 20; k++) least = Math.min(least, p.gap(a.x + ((b.x - a.x) * k) / 20, a.y + ((b.y - a.y) * k) / 20));
    expect(l.width_m).toBeGreaterThanOrEqual(0.6);
  }
  expect(least).toBeGreaterThanOrEqual(s.clearanceM - RES / 2);
  return s;
}
const near = (s: { nodes: { x: number; y: number }[] }, x: number, y: number) => Math.min(...s.nodes.map((n) => Math.hypot(n.x - x, n.y - y)));

describe("suggestRoutes", () => {
  it("follows the middle of an L-shaped corridor", () => {
    const p = new Plan(8, 8).room(1, 1, 7, 2.2).room(1, 1, 2.2, 7).rect(1, 1, 7, 2.2, FREE).rect(1, 1, 2.2, 7, FREE);
    const s = good(p, p.suggest());
    expect(s.nodes.length).toBeLessThanOrEqual(6);
    expect(near(s, 1.6, 1.6)).toBeLessThan(0.4);
    expect(near(s, 6.5, 1.6)).toBeLessThan(0.6);
    expect(near(s, 1.6, 6.5)).toBeLessThan(0.6);
  });
  it("makes a loop around a table and keeps its distance", () => {
    const p = new Plan(6, 6).room(0.5, 0.5, 5.5, 5.5).rect(2.4, 2.4, 3.6, 3.6, 0);
    const s = good(p, p.suggest());
    expect(s.lanes.length).toBeGreaterThanOrEqual(s.nodes.length); // a closed loop
  });
  it("gives a usable route in a square and in a small room", () => {
    for (const size of [4, 1.6]) {
      const p = new Plan(size + 1, size + 1).room(0.5, 0.5, 0.5 + size, 0.5 + size);
      expect(good(p, p.suggest()).lanes.length).toBeGreaterThan(0);
    }
  });
  it("uses a wide doorway but not one that is too narrow", () => {
    const rooms = (door: number) => new Plan(9, 4).room(0.5, 0.5, 4.2, 3.5).room(4.5, 0.5, 8.5, 3.5).rect(4.2, 2 - door / 2, 4.5, 2 + door / 2, FREE);
    const wide = rooms(1);
    const s = good(wide, wide.suggest());
    expect(s.nodes.some((n) => n.x < 4) && s.nodes.some((n) => n.x > 4.7)).toBe(true);
    const narrow = rooms(0.6);
    expect(good(narrow, narrow.suggest(0.3, [[2, 2]])).nodes.every((n) => n.x < 4.2)).toBe(true);
    expect(good(narrow, narrow.suggest(0.3, [[6, 2]])).nodes.every((n) => n.x > 4.5)).toBe(true);
  });
  it("stays where the vehicle is, not in a larger area seen through a window", () => {
    const p = new Plan(14, 6).room(0.5, 1, 3.5, 4).rect(5, 0.5, 13.5, 5.5, FREE);
    expect(good(p, p.suggest(0.3, [[50, 50], [2, 2]])).nodes.every((n) => n.x < 3.6)).toBe(true);
    expect(good(p, p.suggest()).nodes.every((n) => n.x > 5)).toBe(true); // no hint: the largest
  });
  it("is not disturbed by cells the LiDAR missed, but avoids a table leg", () => {
    const clean = new Plan(8, 3).room(0.5, 0.5, 7.5, 2.5);
    const noisy = new Plan(8, 3).room(0.5, 0.5, 7.5, 2.5);
    for (let k = 0; k < 12; k++) noisy.rect(1 + k * 0.5, 1 + (k % 3) * 0.3, 1.05 + k * 0.5, 1.05 + (k % 3) * 0.3, UNKNOWN);
    expect(noisy.suggest()).toEqual(clean.suggest());
    const leg = new Plan(8, 3).room(0.5, 0.5, 7.5, 2.5).rect(4, 1.45, 4.05, 1.5, 0);
    good(leg, leg.suggest());
  });
  it("keeps more distance for a wider vehicle", () => {
    const p = new Plan(6, 4).room(0.5, 0.5, 5.5, 3.5);
    const s = good(p, p.suggest(1));
    expect(s.clearanceM).toBeCloseTo(0.6);
    expect(s.lanes[0]?.width_m).toBeCloseTo(1.2);
  });
  it("explains when there is no room for a route", () => {
    expect(new Plan(3, 3).suggest()).toMatchObject({ ok: false });
    expect(new Plan(3, 3).room(1, 1, 1.5, 1.5).suggest()).toMatchObject({ ok: false });
  });
  it("handles a 50 m hall with racks quickly", () => {
    const p = new Plan(50, 40).room(0.5, 0.5, 49.5, 39.5);
    for (let k = 0; k < 6; k++) p.rect(5 + k * 7, 5, 7 + k * 7, 35, 0);
    const t = performance.now();
    const s = p.suggest(0.6);
    expect(performance.now() - t).toBeLessThan(8000);
    expect(s.ok && s.lanes.length).toBeGreaterThan(12);
  });
});
