// Pure helpers of the Tuning screen (P3.6): parameter drafts against the catalog, version diffs, wizard inputs
// and the live plots. Same ranges as fleet_api.params; the backend and the AGV validate again.

export interface ParamSpec {
  name: string;
  group: string;
  unit: string;
  default: number;
  min: number;
  max: number;
  target: string;
  live: boolean;
  description: string;
  hardware_todo: boolean;
}

export interface InputSpec {
  name: string;
  label: string;
  unit: string;
  default: number | null;
  min: number;
  max: number;
}

export interface CalibrationStatus {
  session_id: string;
  procedure: string;
  title: string;
  phase: "ready" | "running" | "input" | "done" | "failed" | "cancelled";
  message: string;
  moves: boolean;
  inputs: Record<string, number>;
  expects: InputSpec[];
  series: Record<string, [number, number][]>;
  points: [number, number][];
  line: [number, number][];
  result: Record<string, number>;
  proposal: Record<string, number>;
}

/** Wizards in the order an engineer should run them (IMU bias before the rotation check). */
export const PROCEDURES: { id: string; title: string; hint: string }[] = [
  { id: "imu_bias", title: "IMU gyro bias", hint: "AGV still for 10 s" },
  { id: "odometry_linear", title: "Odometry distance", hint: "drives forward 2 m" },
  { id: "odometry_angular", title: "Odometry rotation", hint: "spins once on the spot" },
  { id: "lidar_offset", title: "LiDAR mounting", hint: "facing a flat wall" },
  { id: "steering_zero", title: "Steering zero and range", hint: "creeps 5 cm, then measure" },
  { id: "motor_step", title: "Hub motor step response", hint: "short speed step" },
  { id: "camera_intrinsics", title: "Camera intrinsics", hint: "checkerboard views" },
];

export const POLL_MS = 250; // status polls double as the wizard keepalive (the AGV stops after 1 s without)

export function groups(specs: ParamSpec[]): [string, ParamSpec[]][] {
  const out = new Map<string, ParamSpec[]>();
  for (const s of specs) out.set(s.group, [...(out.get(s.group) ?? []), s]);
  return [...out.entries()];
}

/** Resolved value: the draft, else the stored value, else the catalog default. */
export function valueOf(spec: ParamSpec, stored: Record<string, number>, draft: Record<string, number>): number {
  return draft[spec.name] ?? stored[spec.name] ?? spec.default;
}

export function paramError(spec: ParamSpec, v: number): string | null {
  if (!Number.isFinite(v)) return "enter a number";
  if (v < spec.min || v > spec.max) return `${spec.min}–${spec.max}${spec.unit ? " " + spec.unit : ""}`;
  return null;
}

export function draftErrors(specs: ParamSpec[], stored: Record<string, number>, draft: Record<string, number>): string[] {
  const errs: string[] = [];
  for (const s of specs) {
    const e = paramError(s, valueOf(s, stored, draft));
    if (e) errs.push(`${s.name}: ${e}`);
  }
  const lo = specs.find((s) => s.name === "steering.min_deg");
  const hi = specs.find((s) => s.name === "steering.max_deg");
  if (lo && hi && valueOf(lo, stored, draft) >= valueOf(hi, stored, draft)) {
    errs.push("steering.min_deg must be below steering.max_deg");
  }
  return errs;
}

/** Values to save: everything that is not the catalog default (explicit values stay explicit). */
export function valuesToSave(specs: ParamSpec[], stored: Record<string, number>, draft: Record<string, number>): Record<string, number> {
  const out: Record<string, number> = {};
  for (const s of specs) {
    const v = valueOf(s, stored, draft);
    if (s.name in stored || s.name in draft || v !== s.default) out[s.name] = v;
  }
  return out;
}

/** Names whose value the draft changes, split by when they take effect on the AGV. */
export function pendingChanges(specs: ParamSpec[], stored: Record<string, number>, draft: Record<string, number>) {
  const live: string[] = [];
  const restart: string[] = [];
  for (const s of specs) {
    if (!(s.name in draft)) continue;
    if (draft[s.name] === (stored[s.name] ?? s.default)) continue;
    (s.live ? live : restart).push(s.name);
  }
  return { live, restart };
}

/** A wizard proposal merged into the draft (only known parameters, clamped to their range). */
export function mergeProposal(specs: ParamSpec[], draft: Record<string, number>, proposal: Record<string, number>) {
  const out = { ...draft };
  for (const [k, v] of Object.entries(proposal)) {
    const s = specs.find((x) => x.name === k);
    if (s) out[k] = Math.min(s.max, Math.max(s.min, v));
  }
  return out;
}

export function inputErrors(specs: InputSpec[], values: Record<string, string>): string[] {
  const errs: string[] = [];
  for (const s of specs) {
    const raw = values[s.name] ?? "";
    if (raw.trim() === "") {
      if (s.default === null && !isOptionalEnd(s)) errs.push(`${s.label} is required`);
      continue;
    }
    const v = Number(raw);
    if (!Number.isFinite(v) || v < s.min || v > s.max) errs.push(`${s.label}: ${s.min}–${s.max} ${s.unit}`.trim());
  }
  return errs;
}

/** End-of-wizard measurements without a default may be left empty (the AGV then uses its own reference). */
function isOptionalEnd(s: InputSpec): boolean {
  return ["measured_m", "stop_min_deg", "stop_max_deg"].includes(s.name);
}

export function parseInputs(specs: InputSpec[], values: Record<string, string>): Record<string, number> {
  const out: Record<string, number> = {};
  for (const s of specs) {
    const raw = (values[s.name] ?? "").trim();
    if (raw !== "") out[s.name] = Number(raw);
  }
  return out;
}

export function formatValue(v: number, unit: string): string {
  const digits = Math.abs(v) >= 100 ? 1 : Math.abs(v) >= 1 ? 3 : 5;
  return `${Number(v.toFixed(digits))}${unit ? " " + unit : ""}`;
}

// ------------------------------------------------------------------ plots

export interface Box {
  x0: number;
  x1: number;
  y0: number;
  y1: number;
}

export function bounds(seriesList: [number, number][][], pad = 0.05): Box {
  const pts = seriesList.flat();
  if (!pts.length) return { x0: 0, x1: 1, y0: 0, y1: 1 };
  const x0 = Math.min(...pts.map((p) => p[0]));
  let x1 = Math.max(...pts.map((p) => p[0]));
  let y0 = Math.min(...pts.map((p) => p[1]));
  let y1 = Math.max(...pts.map((p) => p[1]));
  if (x1 - x0 < 1e-9) x1 = x0 + 1;
  if (y1 - y0 < 1e-9) {
    y0 -= 0.5;
    y1 += 0.5;
  }
  const dy = (y1 - y0) * pad;
  return { x0, x1, y0: y0 - dy, y1: y1 + dy };
}

/** SVG polyline points for a series in a w x h box (y up). */
export function polyline(series: [number, number][], b: Box, w: number, h: number): string {
  return series
    .map(([x, y]) => `${(((x - b.x0) / (b.x1 - b.x0)) * w).toFixed(1)},${(h - ((y - b.y0) / (b.y1 - b.y0)) * h).toFixed(1)}`)
    .join(" ");
}

/** Equal-scale box for x/y scatter plots (LiDAR wall). */
export function squareBounds(pts: [number, number][]): Box {
  const b = bounds([pts], 0);
  const span = Math.max(b.x1 - b.x0, b.y1 - b.y0) * 1.1 || 1;
  const cx = (b.x0 + b.x1) / 2;
  const cy = (b.y0 + b.y1) / 2;
  return { x0: cx - span / 2, x1: cx + span / 2, y0: cy - span / 2, y1: cy + span / 2 };
}

export function versionLabel(v: { version: number; based_on: number; note: string }): string {
  const base = v.based_on ? ` (rollback to v${v.based_on})` : "";
  return `v${v.version}${v.note && !v.based_on ? ` · ${v.note}` : base}`;
}
