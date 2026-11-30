// Small live-data components: number ticker, progress / battery rings, arc gauge, sparkline, signal bars, KPI tile.
// They update the DOM directly where values change at telemetry rate, and animate only with transforms / SVG
// attributes (cheap), so 10 AGVs at 10 Hz stay smooth.
import { animate, useReducedMotion } from "motion/react";
import { useEffect, useId, useRef, type ReactNode } from "react";

import { cn } from "../lib/utils";
import { usePrefs } from "../prefs";
import { STATUS_HEX } from "./tokens";

function useReduced(): boolean {
  const os = useReducedMotion() ?? false;
  const app = usePrefs((s) => s.reduceMotion);
  return os || app;
}

/** Animated number (tabular figures). Flashes gently when the value changes. */
export function NumberTicker({ value, decimals = 0, className, suffix, flash = true }: {
  value: number | null | undefined;
  decimals?: number;
  className?: string;
  suffix?: string;
  flash?: boolean;
}) {
  const ref = useRef<HTMLSpanElement>(null);
  const prev = useRef<number | null>(null);
  const reduced = useReduced();
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (value == null || !Number.isFinite(value)) {
      el.textContent = "–";
      prev.current = null;
      return;
    }
    const from = prev.current ?? value;
    prev.current = value;
    const fmt = (v: number) => v.toFixed(decimals);
    if (reduced || from === value) {
      el.textContent = fmt(value);
      return;
    }
    if (flash) {
      if ("animate" in el) el.animate([{ color: "var(--fcs-accent)" }, { color: "inherit" }], { duration: 600, easing: "ease-out" });
    }
    const ctl = animate(from, value, { duration: 0.45, ease: [0.22, 1, 0.36, 1], onUpdate: (v) => (el.textContent = fmt(v)) });
    return () => ctl.stop();
  }, [value, decimals, reduced, flash]);
  return (
    <span className={cn("font-mono tabular-nums", className)}>
      <span ref={ref}>{value == null ? "–" : value.toFixed(decimals)}</span>
      {suffix}
    </span>
  );
}

/** Circular progress ring (0..1). */
export function ProgressRing({ value, size = 44, stroke = 4, color = "var(--fcs-accent)", track = "var(--fcs-border-strong)", children, className, label }: {
  value: number | null;
  size?: number;
  stroke?: number;
  color?: string;
  track?: string;
  children?: ReactNode;
  className?: string;
  label?: string;
}) {
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const v = value == null ? 0 : Math.min(1, Math.max(0, value));
  return (
    <span className={cn("relative inline-flex shrink-0 items-center justify-center", className)} style={{ width: size, height: size }} role={label ? "img" : undefined} aria-label={label}>
      <svg width={size} height={size} className="-rotate-90" aria-hidden>
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={track} strokeWidth={stroke} />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke={color}
          strokeWidth={stroke}
          strokeLinecap="round"
          strokeDasharray={c}
          strokeDashoffset={c * (1 - v)}
          style={{ transition: "stroke-dashoffset 400ms cubic-bezier(.22,1,.36,1), stroke 300ms", filter: `drop-shadow(0 0 4px ${color})` }}
        />
      </svg>
      {children && <span className="absolute inset-0 flex items-center justify-center">{children}</span>}
    </span>
  );
}

export const LOW_BATTERY_PCT = 20;
const WARN_BATTERY_PCT = 35;

export function batteryColor(pct: number | undefined, charging: boolean): string {
  if (pct === undefined) return STATUS_HEX.offline;
  if (charging) return STATUS_HEX.warning;
  if (pct < LOW_BATTERY_PCT) return STATUS_HEX.fault;
  if (pct < WARN_BATTERY_PCT) return STATUS_HEX.warning;
  return STATUS_HEX.running;
}

/** Battery ring with the percentage inside. */
export function BatteryRing({ pct, charging = false, size = 48 }: { pct: number | undefined; charging?: boolean; size?: number }) {
  return (
    <ProgressRing value={pct === undefined ? null : pct / 100} size={size} stroke={4} color={batteryColor(pct, charging)} label={pct === undefined ? "Battery unknown" : `Battery ${Math.round(pct)} %${charging ? ", charging" : ""}`}>
      <span className="font-mono text-xs font-semibold tabular-nums">{pct === undefined ? "–" : Math.round(pct)}</span>
    </ProgressRing>
  );
}

/** 240-degree arc gauge (speed etc.). `max` is the scale end; `limit` draws a marker. */
export function ArcGauge({ value, max, limit, unit, label, size = 160, decimals = 2, color = "var(--fcs-accent)" }: {
  value: number;
  max: number;
  limit?: number;
  unit: string;
  label: string;
  size?: number;
  decimals?: number;
  color?: string;
}) {
  const gid = useId();
  const sweep = 240;
  const start = 150; // degrees, 0 = +x, clockwise in screen space
  const r = size / 2 - 12;
  const cx = size / 2;
  const cy = size / 2;
  const pt = (deg: number, rad = r) => [cx + rad * Math.cos((deg * Math.PI) / 180), cy + rad * Math.sin((deg * Math.PI) / 180)] as const;
  const arc = (from: number, to: number, rad = r) => {
    const [x0, y0] = pt(from, rad);
    const [x1, y1] = pt(to, rad);
    return `M ${x0} ${y0} A ${rad} ${rad} 0 ${to - from > 180 ? 1 : 0} 1 ${x1} ${y1}`;
  };
  const frac = Math.min(1, Math.max(0, value / max));
  const len = (Math.PI * r * sweep) / 180;
  const ticks = Array.from({ length: 11 }, (_, i) => start + (sweep * i) / 10);
  const limitDeg = limit != null ? start + sweep * Math.min(1, limit / max) : null;
  return (
    <div className="relative inline-flex flex-col items-center" role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={max} aria-valuenow={Number(value.toFixed(decimals))}>
      <svg width={size} height={size * 0.82} viewBox={`0 0 ${size} ${size * 0.82}`} aria-hidden>
        <defs>
          <linearGradient id={gid} x1="0" x2="1">
            <stop offset="0" stopColor="var(--fcs-accent-2)" />
            <stop offset="1" stopColor={color} />
          </linearGradient>
        </defs>
        <path d={arc(start, start + sweep)} fill="none" stroke="var(--fcs-border-strong)" strokeWidth={8} strokeLinecap="round" />
        <path
          d={arc(start, start + sweep)}
          fill="none"
          stroke={`url(#${gid})`}
          strokeWidth={8}
          strokeLinecap="round"
          strokeDasharray={len}
          strokeDashoffset={len * (1 - frac)}
          style={{ transition: "stroke-dashoffset 250ms ease-out", filter: "drop-shadow(0 0 6px var(--fcs-accent-glow))" }}
        />
        {ticks.map((d, i) => {
          const [x0, y0] = pt(d, r - 10);
          const [x1, y1] = pt(d, r - (i % 5 === 0 ? 17 : 13));
          return <line key={d} x1={x0} y1={y0} x2={x1} y2={y1} stroke="var(--fcs-subtle)" strokeWidth={i % 5 === 0 ? 1.6 : 1} />;
        })}
        {limitDeg != null && (() => {
          const [x0, y0] = pt(limitDeg, r + 7);
          const [x1, y1] = pt(limitDeg, r - 7);
          return <line x1={x0} y1={y0} x2={x1} y2={y1} stroke={STATUS_HEX.warning} strokeWidth={2.5} strokeLinecap="round" />;
        })()}
      </svg>
      <div className="absolute inset-x-0 top-[38%] flex flex-col items-center">
        <NumberTicker value={value} decimals={decimals} className="text-data font-semibold" flash={false} />
        <span className="text-xs text-muted">{unit}</span>
      </div>
    </div>
  );
}

/** Sparkline (SVG). Draws in once, then updates in place. */
export function Sparkline({ values, width = 96, height = 28, color = "var(--fcs-accent)", className, fill = true }: {
  values: readonly number[];
  width?: number;
  height?: number;
  color?: string;
  className?: string;
  fill?: boolean;
}) {
  const gid = useId();
  if (values.length < 2) return <svg width={width} height={height} className={className} aria-hidden />;
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const span = hi - lo || 1;
  const pts = values.map((v, i) => [(i / (values.length - 1)) * width, height - 2 - ((v - lo) / span) * (height - 4)] as const);
  const d = pts.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  return (
    <svg width={width} height={height} className={cn("overflow-visible", className)} aria-hidden>
      <defs>
        <linearGradient id={gid} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0" stopColor={color} stopOpacity="0.35" />
          <stop offset="1" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      {fill && <path d={`${d} L${width},${height} L0,${height} Z`} fill={`url(#${gid})`} />}
      <path d={d} fill="none" stroke={color} strokeWidth={1.6} strokeLinejoin="round" strokeLinecap="round" pathLength={1} className="fcs-draw" />
    </svg>
  );
}

/** Wi-Fi style signal bars from RSSI (dBm). Wired = full. */
export function SignalBars({ rssi, wired = false, online = true, className }: { rssi: number | null | undefined; wired?: boolean; online?: boolean; className?: string }) {
  const level = !online ? 0 : wired ? 4 : rssi == null ? 2 : rssi > -55 ? 4 : rssi > -65 ? 3 : rssi > -75 ? 2 : 1;
  const color = level >= 3 ? STATUS_HEX.running : level === 2 ? STATUS_HEX.warning : STATUS_HEX.fault;
  return (
    <span className={cn("inline-flex h-4 items-end gap-[2px]", className)} role="img" aria-label={online ? `Signal ${level} of 4` : "No signal"}>
      {[1, 2, 3, 4].map((b) => (
        <span key={b} className="w-[3px] rounded-sm transition-colors" style={{ height: `${b * 25}%`, background: b <= level ? color : "var(--fcs-border-strong)" }} />
      ))}
    </span>
  );
}

/** KPI glass tile: label, animated value, optional sparkline and tone. */
export function KpiTile({ label, value, icon, spark, tone, suffix, decimals = 0, testId }: {
  label: string;
  value: number | null;
  icon?: ReactNode;
  spark?: readonly number[];
  tone?: string;
  suffix?: string;
  decimals?: number;
  testId?: string;
}) {
  return (
    <div className="glass-1 group relative flex min-w-0 items-center gap-3 overflow-hidden rounded-xl px-4 py-3 transition-transform duration-200 hover:-translate-y-0.5" data-testid={testId}>
      <span className="pointer-events-none absolute -right-10 -top-10 h-24 w-24 rounded-full opacity-25 blur-2xl" style={{ background: tone ?? "var(--fcs-accent)" }} aria-hidden />
      {icon && (
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-border bg-panel-2" style={{ color: tone ?? "var(--fcs-accent)" }}>
          {icon}
        </span>
      )}
      <div className="min-w-0 grow">
        <div className="truncate text-xs font-medium text-muted" title={label}>{label}</div>
        <NumberTicker value={value} decimals={decimals} suffix={suffix} className="text-title font-semibold text-fg" />
      </div>
      {spark && spark.length > 1 && (
        <span className="pointer-events-none absolute bottom-2 right-3 opacity-80">
          <Sparkline values={spark} width={64} height={22} color={tone ?? "var(--fcs-accent)"} />
        </span>
      )}
    </div>
  );
}
