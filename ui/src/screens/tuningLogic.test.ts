import { describe, expect, it } from "vitest";

import {
  bounds,
  draftErrors,
  inputErrors,
  mergeProposal,
  parseInputs,
  pendingChanges,
  polyline,
  squareBounds,
  valueOf,
  valuesToSave,
  versionLabel,
  type InputSpec,
  type ParamSpec,
} from "./tuningLogic";

const spec = (name: string, def: number, min: number, max: number, live = true): ParamSpec => ({
  name, group: name.split(".")[0] ?? "", unit: "", default: def, min, max, target: "base", live, description: "", hardware_todo: false,
});
const SPECS = [
  spec("odometry.linear_scale", 1, 0.8, 1.2),
  spec("lidar.yaw_rad", 3.14159, -3.15, 3.15, false),
  spec("steering.min_deg", -90, -180, 0, false),
  spec("steering.max_deg", 90, 0, 180, false),
];

describe("parameter drafts", () => {
  it("resolves, validates and lists what to save", () => {
    const stored = { "odometry.linear_scale": 1.02 };
    expect(valueOf(SPECS[0] as ParamSpec, stored, {})).toBe(1.02);
    expect(valueOf(SPECS[1] as ParamSpec, stored, {})).toBe(3.14159);
    expect(draftErrors(SPECS, stored, { "odometry.linear_scale": 1.5 })[0]).toMatch(/0.8–1.2/);
    expect(draftErrors(SPECS, stored, { "steering.min_deg": 0, "steering.max_deg": 0 })).toContain("steering.min_deg must be below steering.max_deg");
    expect(draftErrors(SPECS, stored, { "odometry.linear_scale": NaN })[0]).toMatch(/number/);
    expect(valuesToSave(SPECS, stored, { "lidar.yaw_rad": 3.1 })).toEqual({ "odometry.linear_scale": 1.02, "lidar.yaw_rad": 3.1 });
  });

  it("splits pending changes into live and after-restart, merges proposals clamped", () => {
    const stored = { "odometry.linear_scale": 1.02 };
    expect(pendingChanges(SPECS, stored, { "odometry.linear_scale": 1.02, "lidar.yaw_rad": 3.0 })).toEqual({ live: [], restart: ["lidar.yaw_rad"] });
    const d = mergeProposal(SPECS, {}, { "odometry.linear_scale": 1.5, "unknown.x": 1 });
    expect(d).toEqual({ "odometry.linear_scale": 1.2 });
  });
});

describe("wizard inputs", () => {
  const specs: InputSpec[] = [
    { name: "wall_distance_m", label: "wall distance", unit: "m", default: null, min: 0.5, max: 8 },
    { name: "measured_m", label: "measured distance", unit: "m", default: null, min: 0.3, max: 6 },
    { name: "distance_m", label: "distance", unit: "m", default: 2, min: 0.5, max: 5 },
  ];
  it("requires what has no default, allows optional measurements empty", () => {
    expect(inputErrors(specs, {})).toEqual(["wall distance is required"]);
    expect(inputErrors(specs, { wall_distance_m: "9" })[0]).toMatch(/0.5–8 m/);
    expect(inputErrors(specs, { wall_distance_m: "3" })).toEqual([]);
    expect(parseInputs(specs, { wall_distance_m: "3", distance_m: " " })).toEqual({ wall_distance_m: 3 });
  });
});

describe("plots and labels", () => {
  it("scales series into the box", () => {
    const s: [number, number][] = [[0, 0], [1, 1]];
    const b = bounds([s], 0);
    expect(polyline(s, b, 100, 50)).toBe("0.0,50.0 100.0,0.0");
    expect(bounds([[[2, 5]]])).toEqual({ x0: 2, x1: 3, y0: 4.45, y1: 5.55 });
    const q = squareBounds([[0, 0], [2, 1]]);
    expect(q.x1 - q.x0).toBeCloseTo(q.y1 - q.y0);
  });
  it("labels versions", () => {
    expect(versionLabel({ version: 3, based_on: 1, note: "rollback to v1" })).toBe("v3 (rollback to v1)");
    expect(versionLabel({ version: 2, based_on: 0, note: "odometry wizard" })).toBe("v2 · odometry wizard");
  });
});
