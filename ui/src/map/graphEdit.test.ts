import { describe, expect, it } from "vitest";

import {
  addLane,
  addNode,
  commit,
  deleteNode,
  emptyGraph,
  groupWarnings,
  history,
  laneAt,
  localIssues,
  moveNode,
  redo,
  reverseLane,
  snap,
  undo,
  updateLane,
  updateNode,
} from "./graphEdit";

function triangle() {
  const [g1, a] = addNode(emptyGraph("hall", "hall"), 1.02, 1.01);
  const [g2, b] = addNode(g1, 5, 1, "station");
  const [g3, c] = addNode(g2, 5, 4, "charger");
  const [g4] = addLane(g3, a, b);
  const [g] = addLane(g4, b, c);
  return { g, a, b, c };
}

describe("route graph editing", () => {
  it("adds nodes with unique typed ids on the 5 cm grid", () => {
    const { g, a, b, c } = triangle();
    expect([a, b, c]).toEqual(["N1", "S1", "C1"]);
    expect(g.nodes?.[0]).toMatchObject({ x: 1, y: 1, type: "waypoint" });
    expect(snap(1.024)).toBeCloseTo(1.0);
    expect(snap(1.026)).toBeCloseTo(1.05);
    const [g2, id] = addNode(g, 0, 0);
    expect(id).toBe("N2");
    expect(g2.nodes).toHaveLength(4);
  });

  it("adds lanes once per node pair, never to the same node", () => {
    const { g, a, b } = triangle();
    expect(g.lanes?.map((l) => [l.id, l.from, l.to])).toEqual([
      ["L1", "N1", "S1"],
      ["L2", "S1", "C1"],
    ]);
    expect(addLane(g, b, a)[1]).toBeNull(); // already connected (either direction)
    expect(addLane(g, a, a)[1]).toBeNull();
    expect(g.lanes?.[0]).toMatchObject({ width_m: 1.2, direction: "two_way", speed_limit: 0.5 });
  });

  it("renames a node everywhere and refuses bad or taken ids", () => {
    const { g } = triangle();
    const g2 = updateNode(g, "S1", { id: "LOAD_1" });
    expect(g2.lanes?.map((l) => [l.from, l.to])).toEqual([
      ["N1", "LOAD_1"],
      ["LOAD_1", "C1"],
    ]);
    expect(() => updateNode(g, "S1", { id: "N1" })).toThrow("already exists");
    expect(() => updateNode(g, "S1", { id: "bad id" })).toThrow();
  });

  it("deleting a node removes its lanes; moving snaps", () => {
    const { g } = triangle();
    const g2 = deleteNode(g, "S1");
    expect(g2.nodes?.map((n) => n.id)).toEqual(["N1", "C1"]);
    expect(g2.lanes).toEqual([]);
    expect(moveNode(g, "N1", 2.333, 3.001).nodes?.[0]).toMatchObject({ x: 2.35, y: 3 });
  });

  it("edits and reverses lanes", () => {
    const { g } = triangle();
    const g2 = reverseLane(updateLane(g, "L1", { direction: "one_way", passing_allowed: true }), "L1");
    expect(g2.lanes?.[0]).toMatchObject({ from: "S1", to: "N1", direction: "one_way", passing_allowed: true });
  });

  it("flags local issues: speed above the limit, bad width, unconnected node", () => {
    const { g } = triangle();
    expect(localIssues(g)).toEqual([]);
    const [bad] = addNode(updateLane(g, "L1", { speed_limit: 0.8, width_m: 0.3 }), 9, 9);
    const issues = localIssues(bad);
    expect(issues.some((i) => i.includes("speed limit"))).toBe(true);
    expect(issues.some((i) => i.includes("width"))).toBe(true);
    expect(issues).toContain("node N2 has no lane");
  });

  it("hit-tests lanes by distance", () => {
    const { g } = triangle();
    expect(laneAt(g, 3, 1.1, 0.3)?.id).toBe("L1");
    expect(laneAt(g, 5.1, 2.5, 0.3)?.id).toBe("L2");
    expect(laneAt(g, 3, 3, 0.3)).toBeNull();
  });

  it("undo / redo", () => {
    const { g } = triangle();
    let h = history(g);
    h = commit(h, deleteNode(h.present, "C1"));
    h = commit(h, deleteNode(h.present, "S1"));
    expect(h.present.nodes).toHaveLength(1);
    h = undo(undo(h));
    expect(h.present).toBe(g);
    h = redo(h);
    expect(h.present.nodes).toHaveLength(2);
    h = commit(h, moveNode(h.present, "N1", 0, 0));
    expect(h.future).toEqual([]);
  });
});

describe("groupWarnings", () => {
  it("shows one line per kind of warning and keeps different kinds apart", () => {
    const narrow = [1, 2, 3].map((i) => `lane L${i} is only 0.6${i} m wide`);
    expect(groupWarnings([...narrow, "intersection N3 (4 lanes) has no lock zone", "intersection N9 (3 lanes) has no lock zone", "lane L1 is 42.0 m long"])).toEqual([
      "lane L1 is only 0.61 m wide (and 2 more like this)",
      "intersection N3 (4 lanes) has no lock zone (and 1 more like this)",
      "lane L1 is 42.0 m long",
    ]);
  });
});
