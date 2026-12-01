import { describe, expect, it } from "vitest";

import type { RouteGraph } from "../generated/fleet_api";
import { classifyRects, factoryLayout, syntheticLayout } from "./factory";

const GRAPH: RouteGraph = {
  graph_id: "g",
  version: 1,
  nodes: [
    { id: "A", x: 0, y: 0 },
    { id: "B", x: 20, y: 0 },
    { id: "C", x: 20, y: 12 },
  ],
  lanes: [
    { id: "L1", from: "A", to: "B", width_m: 2, speed_limit: 0.5 },
    { id: "L2", from: "B", to: "C", width_m: 2, speed_limit: 0.5 },
  ],
};

describe("factory floor layout", () => {
  it("splits map blocks into building walls (edges) and racks (inside)", () => {
    const { walls, racks } = classifyRects([[0, 0, 30, 0.1], [10, 8, 14, 9.2]], [0, 0, 30, 20]);
    expect(walls).toHaveLength(1);
    expect(racks).toEqual([[10, 8, 14, 9.2]]);
  });

  it("builds a synthetic hall around the graph with racks that keep clear of every lane", () => {
    const L = syntheticLayout(GRAPH, [[5, 0]]);
    expect(L.synthetic).toBe(true);
    expect(L.walls).toHaveLength(4);
    expect(L.racks.length).toBeGreaterThan(0);
    // no rack within half the lane width + 1 m of lane L1 (y = 0, x 0..20)
    for (const [x0, y0, x1, y1] of L.racks) {
      const overlapsL1 = x1 > 0 && x0 < 20 && y1 > -2 && y0 < 2;
      expect(overlapsL1).toBe(false);
    }
    expect(L.extent[0]).toBeLessThan(0);
    expect(L.extent[2]).toBeGreaterThan(20);
  });

  it("uses the real map when there is one", () => {
    const L = factoryLayout([[0, 0, 30, 0.1]], [0, 0, 30, 20], GRAPH, []);
    expect(L.synthetic).toBe(false);
    expect(L.extent).toEqual([0, 0, 30, 20]);
  });
});
