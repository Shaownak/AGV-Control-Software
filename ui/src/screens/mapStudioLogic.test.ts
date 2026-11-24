import { describe, expect, it } from "vitest";

import { dragHeading, nearestWithin } from "../map/transform";
import { describeGoal, goalBody, MAX_IMPORT_BYTES, summarizePublish, validateImport, type ImportForm } from "./mapStudioLogic";

const okForm: ImportForm = { mapId: "hall_a", name: "", resolution: "0.05", originX: "-1.5", originY: "0", file: { name: "hall_a.png", size: 1000 } };

describe("validateImport", () => {
  it("accepts a complete form", () => {
    expect(validateImport(okForm)).toEqual([]);
  });

  it("reports each problem", () => {
    expect(validateImport({ ...okForm, mapId: "bad id!" })[0]).toMatch(/Map id/);
    expect(validateImport({ ...okForm, resolution: "2" })[0]).toMatch(/Resolution/);
    expect(validateImport({ ...okForm, resolution: "abc" })[0]).toMatch(/Resolution/);
    expect(validateImport({ ...okForm, originY: "" })[0]).toMatch(/Origin/);
    expect(validateImport({ ...okForm, file: null })[0]).toMatch(/image file/);
    expect(validateImport({ ...okForm, file: { name: "x.png", size: MAX_IMPORT_BYTES + 1 } })[0]).toMatch(/32 MB/);
  });
});

describe("goals", () => {
  it("sends a node goal when a route node was picked, else a pose", () => {
    expect(goalBody({ x: 1, y: 2, theta: null, nodeId: "C1" })).toEqual({ node_id: "C1" });
    expect(goalBody({ x: 1.5, y: 2.25, theta: null, nodeId: null })).toEqual({ x: 1.5, y: 2.25, theta: 0 });
    expect(goalBody({ x: 1, y: 2, theta: Math.PI / 2, nodeId: null }).theta).toBeCloseTo(Math.PI / 2);
  });

  it("describes goals for the operator", () => {
    expect(describeGoal({ x: 1, y: 2, theta: null, nodeId: "S3" })).toBe("node S3");
    expect(describeGoal({ x: 1, y: 2, theta: null, nodeId: null })).toBe("(1.00, 2.00) m, any heading");
    expect(describeGoal({ x: 1, y: 2, theta: Math.PI, nodeId: null })).toBe("(1.00, 2.00) m, 180°");
  });

  it("drag heading needs a real drag", () => {
    expect(dragHeading(0, 0, 0.05, 0)).toBeNull();
    expect(dragHeading(0, 0, 0, 1)).toBeCloseTo(Math.PI / 2);
  });

  it("picks the nearest node within reach", () => {
    const nodes = [
      { id: "A", x: 0, y: 0 },
      { id: "B", x: 1, y: 0 },
    ];
    expect(nearestWithin(nodes, 0.9, 0.1, 0.5)?.id).toBe("B");
    expect(nearestWithin(nodes, 5, 5, 0.5)).toBeNull();
  });
});

describe("summarizePublish", () => {
  it("lists failures first with the AGV names", () => {
    const lines = summarizePublish(
      {
        kind: "map",
        doc_id: "hall_a",
        version: 3,
        results: {
          1: { ok: true, message: "stored", version: 3, activated: true },
          2: { ok: false, message: "AGV did not answer", version: 0, activated: null },
        },
      },
      (id) => `AGV-0${id}`,
    );
    expect(lines).toEqual([
      { agvId: 2, ok: false, text: "AGV-02: AGV did not answer" },
      { agvId: 1, ok: true, text: "AGV-01: v3 stored, active" },
    ]);
  });
});
