import { describe, expect, it } from "vitest";

import { fitBounds, footprint, hitsAgv, MAX_SCALE, panBy, scanPoints, screenToWorld, worldToScreen, zoomAt, type View } from "./transform";

const V: View = { cx: 10, cy: 5, scale: 20, width: 800, height: 600 };

describe("map transform", () => {
  it("maps the view centre to the canvas centre with y up", () => {
    expect(worldToScreen(V, 10, 5)).toEqual([400, 300]);
    expect(worldToScreen(V, 11, 6)).toEqual([420, 280]);
  });

  it("round-trips world <-> screen", () => {
    const [sx, sy] = worldToScreen(V, 3.3, -7.1);
    const [x, y] = screenToWorld(V, sx, sy);
    expect(x).toBeCloseTo(3.3);
    expect(y).toBeCloseTo(-7.1);
  });

  it("zooms around the cursor and respects the limits", () => {
    const z = zoomAt(V, 100, 100, 2);
    const before = screenToWorld(V, 100, 100);
    const after = screenToWorld(z, 100, 100);
    expect(after[0]).toBeCloseTo(before[0]);
    expect(after[1]).toBeCloseTo(before[1]);
    expect(zoomAt(V, 0, 0, 1e6).scale).toBe(MAX_SCALE);
  });

  it("pans by pixels", () => {
    const p = panBy(V, 20, 0); // drag right -> world moves right -> centre moves left
    expect(p.cx).toBeCloseTo(9);
  });

  it("fits bounds inside the canvas", () => {
    const f = fitBounds(V, [0, 0, 30, 20], 40);
    expect(f.cx).toBe(15);
    expect(f.cy).toBe(10);
    const [x0, y0] = worldToScreen(f, 0, 0);
    const [x1, y1] = worldToScreen(f, 30, 20);
    expect(Math.min(x0, x1)).toBeGreaterThanOrEqual(39.9);
    expect(Math.max(x0, x1)).toBeLessThanOrEqual(760.1);
    expect(Math.min(y0, y1)).toBeGreaterThanOrEqual(39.9);
    expect(Math.max(y0, y1)).toBeLessThanOrEqual(560.1);
  });

  it("builds a rotated footprint and hit-tests it", () => {
    const corners = footprint(0, 0, Math.PI / 2);
    // rotated 90 deg: the 0.6 m length now lies along y
    expect(Math.max(...corners.map((c) => c[1]))).toBeCloseTo(0.3);
    expect(Math.max(...corners.map((c) => c[0]))).toBeCloseTo(0.225);
    expect(hitsAgv(0, 0.35, 0, 0, Math.PI / 2)).toBe(true);
    expect(hitsAgv(0.4, 0, 0, 0, Math.PI / 2)).toBe(false);
  });

  it("converts scans to world points, skipping zero ranges", () => {
    const pts = scanPoints({ x: 1, y: 1, theta: Math.PI / 2 }, 0, Math.PI / 2, [1000, 0, 2000]);
    expect(pts).toHaveLength(2);
    expect(pts[0]?.[0]).toBeCloseTo(1);
    expect(pts[0]?.[1]).toBeCloseTo(2); // straight "ahead" = +y
    expect(pts[1]?.[1]).toBeCloseTo(-1); // 180 deg further, 2 m
  });
});
