// Live telemetry chart (uPlot: canvas, built for high-rate data). The chart is created once and fed with setData,
// so it animates smoothly at telemetry rate without re-mounting. One consistent style for every chart.
import "uplot/dist/uPlot.min.css";

import { useEffect, useRef } from "react";
import uPlot from "uplot";

import { cn } from "../lib/utils";

export interface ChartSeries {
  label: string;
  color: string;
  /** Unit shown in the legend. */
  unit?: string;
  width?: number;
  /** Fill under the line with a soft gradient. */
  fill?: boolean;
}

export interface LiveChartProps {
  title: string;
  series: ChartSeries[];
  /** Returns [x (s), ...series] columns; called every `refreshMs`. */
  data: () => uPlot.AlignedData;
  refreshMs?: number;
  height?: number;
  yRange?: [number, number];
  /** The y range always includes at least this span (so a flat zero line does not show 0..100). */
  softRange?: [number, number];
  className?: string;
}

function cssVar(name: string, fallback: string): string {
  if (typeof document === "undefined") return fallback;
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
}

export function LiveChart({ title, series, data, refreshMs = 200, height = 180, yRange, softRange, className }: LiveChartProps) {
  const host = useRef<HTMLDivElement>(null);
  const dataRef = useRef(data);
  useEffect(() => {
    dataRef.current = data;
  });

  useEffect(() => {
    const el = host.current;
    if (!el || typeof window.matchMedia !== "function") return; // jsdom: no canvas charts
    const grid = cssVar("--fcs-border", "rgba(148,163,184,0.12)");
    const text = cssVar("--fcs-muted", "#9aa8bd");
    const font = "12px 'Inter Variable', sans-serif";
    const axis: uPlot.Axis = { stroke: text, grid: { stroke: grid, width: 1 }, ticks: { stroke: grid, width: 1 }, font, size: 42 };
    const opts: uPlot.Options = {
      width: el.clientWidth || 400,
      height,
      padding: [8, 8, 0, 0],
      legend: { show: true, live: true },
      cursor: { points: { size: 6 } },
      scales: {
        x: { time: false },
        y: yRange
          ? { range: yRange }
          : softRange
            ? { range: (_u, min, max) => [Math.min(min, softRange[0]), Math.max(max, softRange[1])] as uPlot.Range.MinMax }
            : { auto: true },
      },
      axes: [{ ...axis, values: (_u, vals) => vals.map((v) => `${+v.toFixed(1)} s`) }, axis],
      series: [
        { label: "t" },
        ...series.map((s) => ({
          label: s.unit ? `${s.label} (${s.unit})` : s.label,
          stroke: s.color,
          width: s.width ?? 2,
          fill: s.fill
            ? (u: uPlot) => {
                if (!Number.isFinite(u.bbox.top) || !Number.isFinite(u.bbox.height) || u.bbox.height <= 0) return `${s.color}33`;
                const g = u.ctx.createLinearGradient(0, u.bbox.top, 0, u.bbox.top + u.bbox.height);
                g.addColorStop(0, `${s.color}55`);
                g.addColorStop(1, `${s.color}00`);
                return g;
              }
            : undefined,
          points: { show: false },
        })),
      ],
    };
    const plot = new uPlot(opts, dataRef.current(), el);
    const t = setInterval(() => plot.setData(dataRef.current()), refreshMs);
    const ro = new ResizeObserver(() => plot.setSize({ width: el.clientWidth, height }));
    ro.observe(el);
    return () => {
      clearInterval(t);
      ro.disconnect();
      plot.destroy();
    };
  }, [series, refreshMs, height, yRange, softRange]);

  return (
    <figure className={cn("glass-1 rounded-xl p-4", className)}>
      <figcaption className="mb-2 text-xs font-semibold uppercase tracking-[0.08em] text-muted">{title}</figcaption>
      <div ref={host} className="fcs-chart w-full" role="img" aria-label={`${title} chart`} />
    </figure>
  );
}
