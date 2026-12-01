// Design tokens shared by code that cannot read CSS (PixiJS map, three.js scene, charts, sound). The CSS side lives in
// src/index.css; both are kept in step here (one place per value).
import { BRANDING, type AccentDef } from "../branding";
import type { Tone } from "../status";

/** Semantic status colours: fixed everywhere (UI fills, 2D map, 3D scene, lights legend). */
export const STATUS_HEX: Record<Tone, string> = {
  running: "#22c55e",
  idle: "#3b82f6",
  warning: "#f59e0b",
  fault: "#ef4444",
  offline: "#64748b",
};

export const STATUS_NUM: Record<Tone, number> = Object.fromEntries(
  Object.entries(STATUS_HEX).map(([k, v]) => [k, parseInt(v.slice(1), 16)]),
) as Record<Tone, number>;

/** UI motion (ms): 150-300 for UI, never blocking input. */
export const MOTION = {
  fast: 0.15,
  base: 0.22,
  slow: 0.3,
  ease: [0.22, 1, 0.36, 1] as [number, number, number, number],
  spring: { type: "spring" as const, stiffness: 420, damping: 34, mass: 0.8 },
};

export function accentDef(id: string): AccentDef {
  return BRANDING.accents[id] ?? BRANDING.accents[BRANDING.defaultAccent] ?? { dark: "#f2f2f2", light: "#111111", secondary: "#f2f2f2", label: "Graphite" };
}

function hexToRgb(hex: string): [number, number, number] {
  const n = parseInt(hex.replace("#", ""), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

/** Relative luminance (WCAG). */
export function luminance(hex: string): number {
  const [r, g, b] = hexToRgb(hex).map((c) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

/** Write the accent CSS variables for the theme (runtime, from branding or Settings > Appearance). The accent is used
 * flat (selection, focus, primary buttons): no glow and no gradient. */
export function applyAccent(id: string, theme: "dark" | "light", root: HTMLElement = document.documentElement): void {
  const a = accentDef(id);
  const main = theme === "dark" ? a.dark : a.light;
  const [r, g, b] = hexToRgb(main);
  root.style.setProperty("--fcs-accent", main);
  root.style.setProperty("--fcs-accent-strong", main);
  // Text on an accent fill: whichever of near-black / white reads better.
  root.style.setProperty("--fcs-accent-fg", contrast(main, "#0a0a0a") >= contrast(main, "#ffffff") ? "#0a0a0a" : "#ffffff");
  root.style.setProperty("--fcs-accent-2", main);
  root.style.setProperty("--fcs-accent-soft", `rgb(${r} ${g} ${b} / ${theme === "dark" ? 0.1 : 0.08})`);
  root.style.setProperty("--fcs-accent-glow", "transparent");
}

/** Current accent as a hex string (for canvas / WebGL). */
export function currentAccent(): string {
  if (typeof document === "undefined") return "#f2f2f2";
  const v = getComputedStyle(document.documentElement).getPropertyValue("--fcs-accent").trim();
  return v.startsWith("#") ? v : "#f2f2f2";
}
