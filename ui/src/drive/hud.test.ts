import { describe, expect, it } from "vitest";

import { CAUTION_M, NEAR_M, proximitySectors, rangeColor } from "./Hud";

describe("cockpit proximity radar", () => {
  it("bins LiDAR and sonar ranges into sectors around the AGV (sector 0 = forward)", () => {
    const scan = { agv_id: 1, angle_min: 0, angle_increment: Math.PI / 2, ranges_mm: [800, 3000, 2500, 400] };
    const s = proximitySectors(scan, undefined, 4);
    expect(s).toEqual([0.8, 3, 2.5, 0.4]);
    const withSonar = proximitySectors(scan, { agv_id: 1, ranges_mm: [300] }, 4);
    expect(withSonar[0]).toBe(0.3); // the nearer reading wins
  });

  it("ignores missing readings and colours by distance", () => {
    expect(proximitySectors(undefined, undefined, 3)).toEqual([null, null, null]);
    expect(rangeColor(NEAR_M - 0.1)).toBe("#ef4444");
    expect(rangeColor(CAUTION_M - 0.1)).toBe("#f59e0b");
    expect(rangeColor(CAUTION_M + 1)).toBe("#22c55e");
  });
});
