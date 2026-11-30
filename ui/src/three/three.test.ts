import { describe, expect, it } from "vitest";

import { mergeRects, occupancyFromGray, type MapInfo } from "../map/mapData";
import { pointVelocity } from "./AgvModel";
import { classifyRenderer, QUALITY } from "./quality";
import { laneGeometry } from "./SceneParts";

const META: MapInfo = { map_id: "m", version: 1, resolution_m: 0.5, origin: { x: 0, y: 0 }, width: 4, height: 3 };

function gray(rows: string[]): Uint8ClampedArray {
  // '#' = occupied (0), '.' = free (254)
  const out = new Uint8ClampedArray(rows.length * (rows[0]?.length ?? 0) * 4);
  rows.forEach((r, y) => Array.from(r).forEach((ch, x) => out.fill(ch === "#" ? 0 : 254, (y * r.length + x) * 4, (y * r.length + x) * 4 + 4)));
  return out;
}

describe("occupancy to wall boxes", () => {
  it("merges occupied cells into few rectangles in world metres (image row 0 = top)", () => {
    const g = occupancyFromGray(gray(["####", "#..#", "####"]), 4, 3, META, 1);
    const rects = mergeRects(g);
    const area = rects.reduce((a, [x0, y0, x1, y1]) => a + (x1 - x0) * (y1 - y0), 0);
    expect(area).toBeCloseTo(10 * 0.25); // 10 occupied cells of 0.5 m
    expect(rects.length).toBeLessThanOrEqual(4);
    // The top row is at the map's max y.
    expect(rects.some(([, , , y1]) => Math.abs(y1 - 1.5) < 1e-9)).toBe(true);
  });

  it("downsampling keeps any occupied pixel", () => {
    const g = occupancyFromGray(gray(["#...", "....", "...."]), 4, 3, META, 2);
    expect(g.w).toBe(2);
    expect(g.h).toBe(2);
    expect([...g.cells]).toEqual([1, 0, 0, 0]);
  });
});

describe("quality presets", () => {
  it("classifies GPUs for the Auto preset", () => {
    expect(classifyRenderer("ANGLE (Intel, Intel(R) UHD Graphics 620 Direct3D11)")).toBe("balanced");
    expect(classifyRenderer("ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 Direct3D11)")).toBe("high");
    expect(classifyRenderer("Google SwiftShader")).toBe("performance");
  });

  it("Performance drops postprocessing, shadows and particles", () => {
    expect(QUALITY.performance).toMatchObject({ postprocessing: false, shadows: false, particles: false });
  });
});

describe("AGV model kinematics", () => {
  it("adds the rotation to a point's velocity", () => {
    const m = { vx: 0.2, vy: 0, wz: 1, steering: null };
    expect(pointVelocity(m, 0, 0.225)).toEqual([0.2 - 0.225, 0]);
    expect(pointVelocity(m, 0.3, 0)).toEqual([0.2, 0.3]);
  });
});

describe("lanes", () => {
  it("derives length, midpoint and heading of each lane", () => {
    const lanes = laneGeometry({
      graph_id: "g",
      version: 1,
      nodes: [
        { id: "A", x: 0, y: 0 },
        { id: "B", x: 0, y: 4 },
      ],
      lanes: [{ id: "L", from: "A", to: "B", width_m: 2, speed_limit: 0.5, direction: "one_way" }],
    });
    expect(lanes[0]?.len).toBe(4);
    expect(lanes[0]?.mid).toEqual([0, 2]);
    expect(lanes[0]?.angle).toBeCloseTo(Math.PI / 2);
  });
});
