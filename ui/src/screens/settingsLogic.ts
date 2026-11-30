// Pure helpers of the Settings screen (site roster + detection rules). Same rules as fleet_api.formats, so the
// engineer sees mistakes before publishing; the backend validates again.

export type Zone = "ahead" | "behind" | "left" | "right" | "any";
export type Action = "slow" | "stop" | "alarm";

export interface RuleDraft {
  name: string;
  class_name: string;
  zone: Zone;
  within_m: number;
  action: Action;
  speed_m_s?: number | null;
  min_score: number;
  hold_s: number;
}

export const ZONES: Zone[] = ["ahead", "behind", "left", "right", "any"];
export const ACTIONS: Action[] = ["slow", "stop", "alarm"];
export const MAX_RANGE_M = 20;
export const SPEED_MIN_M_S = 0.05;
export const SPEED_MAX_M_S = 0.5; // fleet limit (fleet_api.limits)
export const MAX_RULES = 50;
const NAME_RE = /^[A-Za-z0-9_-]{1,32}$/;

export function newRule(existing: RuleDraft[]): RuleDraft {
  let i = existing.length + 1;
  while (existing.some((r) => r.name === `rule-${i}`)) i += 1;
  return { name: `rule-${i}`, class_name: "person", zone: "ahead", within_m: 3, action: "slow", speed_m_s: 0.2, min_score: 0.5, hold_s: 1 };
}

/** The rule as the API wants it: speed only for slow. */
export function normalizeRule(r: RuleDraft): RuleDraft {
  const out: RuleDraft = { ...r };
  if (r.action === "slow") out.speed_m_s = r.speed_m_s ?? 0.2;
  else delete out.speed_m_s;
  return out;
}

export function ruleErrors(r: RuleDraft, all: RuleDraft[]): string[] {
  const e: string[] = [];
  if (!NAME_RE.test(r.name)) e.push("name: letters, digits, _ or -, up to 32");
  else if (all.filter((o) => o.name === r.name).length > 1) e.push(`name ${r.name} is used twice`);
  if (!r.class_name.trim()) e.push("class is required");
  if (!(r.within_m > 0 && r.within_m <= MAX_RANGE_M)) e.push(`distance must be 0–${MAX_RANGE_M} m`);
  if (r.action === "slow") {
    const v = r.speed_m_s ?? NaN;
    if (!(v >= SPEED_MIN_M_S && v <= SPEED_MAX_M_S)) e.push(`slow speed must be ${SPEED_MIN_M_S}–${SPEED_MAX_M_S} m/s`);
  }
  if (!(r.min_score >= 0.05 && r.min_score <= 1)) e.push("min score must be 0.05–1");
  if (!(r.hold_s >= 0 && r.hold_s <= 60)) e.push("hold must be 0–60 s");
  return e;
}

export function allErrors(rules: RuleDraft[]): string[] {
  const out = rules.flatMap((r) => ruleErrors(r, rules).map((m) => `${r.name || "(unnamed)"}: ${m}`));
  if (rules.length > MAX_RULES) out.push(`at most ${MAX_RULES} rules`);
  return out;
}

export function describeRule(r: RuleDraft): string {
  const what = r.action === "slow" ? `slow to ${r.speed_m_s ?? "?"} m/s` : r.action;
  return `${r.class_name} within ${r.within_m} m ${r.zone} → ${what}`;
}

/** "1, 2 3" -> [1, 2, 3]; an error text for anything else. */
export function parseIds(text: string): number[] | string {
  const parts = text.split(/[\s,;]+/).filter(Boolean);
  if (!parts.length) return "enter at least one AGV id";
  const ids = parts.map((p) => Number(p));
  if (ids.some((n) => !Number.isInteger(n) || n < 1 || n > 65535)) return "AGV ids are whole numbers 1–65535";
  if (new Set(ids).size !== ids.length) return "an AGV id is listed twice";
  return [...ids].sort((a, b) => a - b);
}

export interface PublishLine {
  agv: string;
  ok: boolean;
  message: string;
}

export function publishLines(results: Record<string, { ok: boolean; message: string }> | undefined): PublishLine[] {
  return Object.entries(results ?? {})
    .map(([agv, r]) => ({ agv: `AGV-${agv.padStart(2, "0")}`, ok: r.ok, message: r.message }))
    .sort((a, b) => a.agv.localeCompare(b.agv));
}
