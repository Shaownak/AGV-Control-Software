// Pure helpers of the Missions screen (unit-tested in missionsLogic.test.ts). The format and its rules are
// docs/mission_format.md / fleet_api.formats.MissionProgram; the server validates again against the route graph.
import type { MissionProgram, MissionProgress, MissionRule, MissionStep, NodeType, RouteGraph, StepType } from "../generated/fleet_api";

export const STEP_TYPES: { type: StepType; label: string; help: string }[] = [
  { type: "go_to", label: "Go to", help: "Drive to a node over the route graph (zone locks included)." },
  { type: "wait_s", label: "Wait", help: "Wait in place for a number of seconds." },
  { type: "wait_for_signal", label: "Wait for signal", help: "Wait until the signal is set (Run panel, or the fleet API)." },
  { type: "dock", label: "Dock", help: "Reserve a dock / charger node and dock on it." },
  { type: "charge_until_pct", label: "Charge until", help: "Stay docked until the battery reaches the value (goes to a free charger first)." },
  { type: "loop", label: "Loop", help: "Jump back to the first step; 0 = forever. Must be the last step." },
];

export const MAX_WAIT_S = 86_400;
export const ID_PATTERN = /^[A-Za-z0-9_-]{1,32}$/;
export const DEFAULT_CHARGE_BELOW_PCT = 25;
export const DEFAULT_RESUME_ABOVE_PCT = 80;

export function newStep(type: StepType): MissionStep {
  switch (type) {
    case "go_to":
    case "dock":
      return { type, target: "" };
    case "wait_s":
      return { type, value: 10 };
    case "wait_for_signal":
      return { type, target: "", timeout_s: 0 };
    case "charge_until_pct":
      return { type, value: DEFAULT_RESUME_ABOVE_PCT };
    case "loop":
      return { type, value: 0 };
  }
}

export function newMission(missionId: string, graphId: string): MissionProgram {
  return { format: "fcs.mission", format_version: 1, mission_id: missionId, version: 0, name: "", route_graph_id: graphId, steps: [newStep("go_to")], rules: [] };
}

export function chargeRule(): MissionRule {
  return { type: "charge_below_pct", value: DEFAULT_CHARGE_BELOW_PCT, target: "", resume_above_pct: DEFAULT_RESUME_ABOVE_PCT };
}

/** Nodes a step may target: docks for `dock`, every node for `go_to`. */
export function targetNodes(graph: RouteGraph | null | undefined, type: StepType): { id: string; type: NodeType }[] {
  const nodes = (graph?.nodes ?? []).map((n) => ({ id: n.id, type: n.type ?? "waypoint" }));
  return type === "dock" ? nodes.filter((n) => n.type === "dock" || n.type === "charger") : nodes;
}

/** Checks the editor can make before asking the server (which also checks nodes and reachability). */
export function localErrors(m: MissionProgram): string[] {
  const out: string[] = [];
  if (!ID_PATTERN.test(m.mission_id)) out.push("Mission id: 1-32 letters, digits, _ or -.");
  if (!m.route_graph_id) out.push("Pick the route graph the steps refer to.");
  if (m.steps.length === 0) out.push("Add at least one step.");
  m.steps.forEach((s, i) => {
    const n = i + 1;
    if ((s.type === "go_to" || s.type === "dock" || s.type === "wait_for_signal") && !s.target) out.push(`Step ${n}: needs a ${s.type === "wait_for_signal" ? "signal name" : "node"}.`);
    const v = s.value ?? 0;
    if (s.type === "wait_s" && !(v >= 0 && v <= MAX_WAIT_S)) out.push(`Step ${n}: wait 0-${MAX_WAIT_S} s.`);
    if (s.type === "charge_until_pct" && !(v >= 1 && v <= 100)) out.push(`Step ${n}: charge to 1-100 %.`);
    if (s.type === "loop" && (!Number.isInteger(v) || v < 0)) out.push(`Step ${n}: loop count must be a whole number (0 = forever).`);
    if (s.type === "loop" && i !== m.steps.length - 1) out.push(`Step ${n}: loop must be the last step.`);
    if ((s.timeout_s ?? 0) < 0) out.push(`Step ${n}: timeout cannot be negative.`);
  });
  (m.rules ?? []).forEach((r, i) => {
    if (!(r.value > 0 && r.value < 100)) out.push(`Rule ${i + 1}: charge below 1-99 %.`);
    if ((r.resume_above_pct ?? DEFAULT_RESUME_ABOVE_PCT) <= r.value) out.push(`Rule ${i + 1}: resume above must be higher than the threshold.`);
  });
  return out;
}

/** One line per step for lists and the run panel. */
export function describeStep(s: MissionStep): string {
  const v = s.value ?? 0;
  switch (s.type) {
    case "go_to":
      return `Go to ${s.target || "?"}${s.loaded_after === true ? " (loaded after)" : s.loaded_after === false ? " (empty after)" : ""}`;
    case "wait_s":
      return `Wait ${v} s`;
    case "wait_for_signal":
      return `Wait for signal "${s.target || "?"}"${s.timeout_s ? ` (alarm after ${s.timeout_s} s)` : ""}`;
    case "dock":
      return `Dock at ${s.target || "?"}`;
    case "charge_until_pct":
      return `Charge until ${v} %`;
    case "loop":
      return v === 0 ? "Loop forever" : `Loop ${v}×`;
  }
}

export function moveStep(steps: MissionStep[], index: number, delta: -1 | 1): MissionStep[] {
  const j = index + delta;
  if (j < 0 || j >= steps.length) return steps;
  const out = [...steps];
  [out[index], out[j]] = [out[j] as MissionStep, out[index] as MissionStep];
  return out;
}

/** Text for an AGV's mission progress (AgvStatus.mission). */
export function progressText(p: MissionProgress | null | undefined): string {
  if (!p?.mission_id || !p.state || p.state === "none") return "No mission";
  const step = `step ${(p.step ?? 0) + 1}/${p.step_count ?? 0}`;
  return `${p.mission_id} · ${step} · ${p.state}`;
}

/** Clean document for the server: no empty optional fields, ids trimmed. */
export function toDoc(m: MissionProgram): MissionProgram {
  return {
    ...m,
    mission_id: m.mission_id.trim(),
    steps: m.steps.map((s) => {
      const out: MissionStep = { type: s.type };
      if (s.target) out.target = s.target.trim();
      if (s.value) out.value = s.value;
      if (s.timeout_s) out.timeout_s = s.timeout_s;
      if (s.loaded_after != null) out.loaded_after = s.loaded_after;
      return out;
    }),
    rules: (m.rules ?? []).map((r) => ({ ...r, target: r.target ?? "" })),
  };
}

/** Move a step from one index to another (drag and drop). Pure. */
export function reorderStep(steps: MissionStep[], from: number, to: number): MissionStep[] {
  if (from === to || from < 0 || from >= steps.length || to < 0 || to >= steps.length) return steps;
  const out = [...steps];
  const [s] = out.splice(from, 1);
  if (s) out.splice(to, 0, s);
  return out;
}
