import { describe, expect, it } from "vitest";

import type { RouteGraph } from "../generated/fleet_api";
import { chargeRule, describeStep, localErrors, moveStep, newMission, newStep, progressText, targetNodes, toDoc } from "./missionsLogic";

const graph = {
  graph_id: "hall",
  version: 1,
  map_id: "m",
  nodes: [
    { id: "S1", x: 0, y: 0, type: "station" },
    { id: "D1", x: 1, y: 0, type: "dock" },
    { id: "C1", x: 2, y: 0, type: "charger" },
  ],
  lanes: [],
} as RouteGraph;

describe("missions logic", () => {
  it("starts a valid-looking mission and checks it locally", () => {
    const m = newMission("loop_a", "hall");
    expect(localErrors(m)).toEqual(["Step 1: needs a node."]);
    m.steps = [{ type: "go_to", target: "S1" }, newStep("wait_s"), { type: "loop", value: 0 }];
    expect(localErrors(m)).toEqual([]);
    expect(localErrors({ ...m, mission_id: "bad id" })[0]).toMatch(/Mission id/);
    expect(localErrors({ ...m, route_graph_id: "" })).toContain("Pick the route graph the steps refer to.");
    expect(localErrors({ ...m, steps: [{ type: "loop", value: 0 }, { type: "go_to", target: "S1" }] })).toContain("Step 1: loop must be the last step.");
    expect(localErrors({ ...m, steps: [{ type: "charge_until_pct", value: 150 }] })).toContain("Step 1: charge to 1-100 %.");
    expect(localErrors({ ...m, steps: [{ type: "loop", value: 1.5 }] })[0]).toMatch(/whole number/);
    expect(localErrors({ ...m, rules: [{ ...chargeRule(), resume_above_pct: 20 }] })[0]).toMatch(/resume above/);
  });

  it("describes steps and progress", () => {
    expect(describeStep({ type: "go_to", target: "S1", loaded_after: true })).toBe("Go to S1 (loaded after)");
    expect(describeStep({ type: "wait_for_signal", target: "s1_loaded", timeout_s: 600 })).toBe('Wait for signal "s1_loaded" (alarm after 600 s)');
    expect(describeStep({ type: "loop", value: 0 })).toBe("Loop forever");
    expect(describeStep({ type: "loop", value: 3 })).toBe("Loop 3×");
    expect(progressText({ mission_id: "loop_a", step: 1, step_count: 5, state: "running" })).toBe("loop_a · step 2/5 · running");
    expect(progressText({ state: "none" })).toBe("No mission");
  });

  it("filters dock targets, moves steps, cleans the document", () => {
    expect(targetNodes(graph, "dock").map((n) => n.id)).toEqual(["D1", "C1"]);
    expect(targetNodes(graph, "go_to")).toHaveLength(3);
    const steps = [newStep("go_to"), newStep("wait_s")];
    expect(moveStep(steps, 1, -1).map((s) => s.type)).toEqual(["wait_s", "go_to"]);
    expect(moveStep(steps, 0, -1)).toBe(steps);
    const doc = toDoc({ ...newMission(" a ", "hall"), steps: [{ type: "go_to", target: " S1 ", value: 0, timeout_s: 0, loaded_after: null }] });
    expect(doc.mission_id).toBe("a");
    expect(doc.steps[0]).toEqual({ type: "go_to", target: "S1" });
  });
});

describe("drag and drop reorder", () => {
  it("moves a step to the drop position and ignores bad indices", async () => {
    const { reorderStep } = await import("./missionsLogic");
    const steps = [{ type: "go_to" as const, target: "A" }, { type: "wait_s" as const, value: 1 }, { type: "loop" as const, value: 0 }];
    expect(reorderStep(steps, 0, 2).map((s) => s.type)).toEqual(["wait_s", "loop", "go_to"]);
    expect(reorderStep(steps, 2, 0).map((s) => s.type)).toEqual(["loop", "go_to", "wait_s"]);
    expect(reorderStep(steps, 5, 0)).toBe(steps);
  });
});
