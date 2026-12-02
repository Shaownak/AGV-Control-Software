// Cockpit HUD instruments for Manual Drive (UI.8): heading tape, wheel-angle indicator with preset preview, obstacle
// proximity radar from LiDAR (and sonar), dead-man pill. Pure maths is exported for tests.
import { Hand } from "lucide-react";

import type { ScanMsg, SonarMsg } from "../api/types";
import { STATUS_HEX } from "../design-system/tokens";
import { cn } from "../lib/utils";
import type { Preset } from "./teleopMath";

/** Proximity thresholds (m) for the radar colours. */
export const NEAR_M = 0.6;
export const CAUTION_M = 1.5;
/** Sonar mounting angles (rad, CCW from forward). TODO(hardware): the real mounting angles are not in the fleet API
 * yet (blocker "sonar mounting angles"); these match the simulator (8 sonars every 45 degrees). */
export const SONAR_ANGLES_RAD = Array.from({ length: 8 }, (_, i) => (i * Math.PI) / 4);

/** Minimum range (m) per sector around the AGV (sector 0 centred on forward, CCW). Pure. */
export function proximitySectors(scan: ScanMsg | undefined, sonar: SonarMsg | undefined, sectors = 12): (number | null)[] {
  const out: (number | null)[] = Array.from({ length: sectors }, () => null);
  const width = (2 * Math.PI) / sectors;
  const put = (angle: number, range: number) => {
    if (!(range > 0.02) || !Number.isFinite(range)) return;
    const a = ((angle % (2 * Math.PI)) + 2 * Math.PI + width / 2) % (2 * Math.PI);
    const i = Math.floor(a / width) % sectors;
    const prev = out[i];
    out[i] = prev == null ? range : Math.min(prev, range);
  };
  if (scan) scan.ranges_mm.forEach((r, i) => put(scan.angle_min + i * scan.angle_increment, r / 1000));
  if (sonar) sonar.ranges_mm.forEach((r, i) => put(SONAR_ANGLES_RAD[i] ?? 0, r / 1000));
  return out;
}

export function rangeColor(r: number | null): string {
  if (r == null) return "rgba(148,163,184,0.18)";
  if (r < NEAR_M) return STATUS_HEX.fault;
  if (r < CAUTION_M) return STATUS_HEX.warning;
  return STATUS_HEX.running;
}

function arc(cx: number, cy: number, r0: number, r1: number, a0: number, a1: number): string {
  // Screen angles: 0 = up (forward), clockwise positive for drawing; map CCW angles by negating.
  const p = (r: number, a: number) => [cx + r * Math.sin(a), cy - r * Math.cos(a)] as const;
  const [x0, y0] = p(r1, a0);
  const [x1, y1] = p(r1, a1);
  const [x2, y2] = p(r0, a1);
  const [x3, y3] = p(r0, a0);
  return `M${x0},${y0} A${r1},${r1} 0 0 1 ${x1},${y1} L${x2},${y2} A${r0},${r0} 0 0 0 ${x3},${y3} Z`;
}

export function ProximityRadar({ sectors, size = 180 }: { sectors: (number | null)[]; size?: number }) {
  const c = size / 2;
  const n = sectors.length;
  const w = (2 * Math.PI) / n;
  const nearest = sectors.reduce<number | null>((m, r) => (r == null ? m : m == null ? r : Math.min(m, r)), null);
  return (
    <div className="flex flex-col items-center" role="img" aria-label={nearest == null ? "No obstacle data" : `Nearest obstacle ${nearest.toFixed(2)} metres`}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden>
        <circle cx={c} cy={c} r={c - 4} fill="rgba(0,0,0,0.35)" stroke="rgba(255,255,255,0.12)" />
        <circle cx={c} cy={c} r={c * 0.62} fill="none" stroke="rgba(255,255,255,0.08)" strokeDasharray="3 4" />
        {sectors.map((r, i) => {
          // sector i is centred on CCW angle i*w from forward; screen draws clockwise, so negate
          const mid = -i * w;
          const col = rangeColor(r);
          const strength = r == null ? 0.25 : Math.max(0.35, Math.min(1, 1.6 - r / CAUTION_M));
          return (
            <path
              key={i}
              d={arc(c, c, c * 0.42, c - 8, mid - w / 2 + 0.03, mid + w / 2 - 0.03)}
              fill={col}
              opacity={strength}
              style={{ transition: "fill 200ms, opacity 200ms" }}
            />
          );
        })}
        {/* AGV top view, forward up */}
        <rect x={c - 13} y={c - 17} width={26} height={34} rx={4} fill="#262626" stroke="#e5e5e5" strokeWidth={1.5} />
        <path d={`M${c - 6},${c - 10} L${c},${c - 16} L${c + 6},${c - 10}`} fill="none" stroke="#e5e5e5" strokeWidth={2} strokeLinecap="round" />
      </svg>
      <div className="font-mono text-sm text-white/85">{nearest == null ? "–" : `${nearest.toFixed(2)} m`}</div>
    </div>
  );
}

/** Heading tape (degrees, 0 = map +x). */
export function HeadingTape({ thetaRad }: { thetaRad: number | undefined }) {
  const deg = thetaRad == null ? null : ((((thetaRad * 180) / Math.PI) % 360) + 360) % 360;
  const px = 3; // px per degree
  const ticks = [];
  if (deg != null) {
    for (let d = Math.floor(deg / 10) * 10 - 60; d <= deg + 60; d += 10) {
      const x = 150 + (d - deg) * px;
      const norm = ((d % 360) + 360) % 360;
      ticks.push(
        <g key={d}>
          <line x1={x} x2={x} y1={norm % 30 === 0 ? 18 : 24} y2={32} stroke="rgba(255,255,255,0.6)" strokeWidth={1} />
          {norm % 30 === 0 && (
            <text x={x} y={13} textAnchor="middle" fill="rgba(255,255,255,0.75)" fontSize="11" fontFamily="Geist Mono Variable, monospace">
              {norm}
            </text>
          )}
        </g>,
      );
    }
  }
  return (
    <div className="flex flex-col items-center" role="img" aria-label={deg == null ? "Heading unknown" : `Heading ${Math.round(deg)} degrees`}>
      <svg width={300} height={36} viewBox="0 0 300 36" aria-hidden style={{ maskImage: "linear-gradient(90deg, transparent, black 20%, black 80%, transparent)" }}>
        {ticks}
        <path d="M150,34 L144,26 L156,26 Z" fill="#ffffff" />
      </svg>
      <span className="-mt-0.5 font-mono text-lg font-semibold text-white">{deg == null ? "–" : `${String(Math.round(deg)).padStart(3, "0")}°`}</span>
    </div>
  );
}

/** Nominal wheel angles (deg) of each preset, for the live preview. */
export const PRESET_WHEELS: Record<Preset, [number, number]> = { normal: [0, 0], crab: [90, 90], spin: [0, 0] };

function Wheel({ live: l, ghost: g, label, spinDir, preset }: { live: number | null; ghost: number; label: string; spinDir: number; preset: Preset }) {
  return (
    <div className="flex flex-col items-center gap-1">
      <svg width={64} height={64} viewBox="-32 -32 64 64" aria-hidden>
        <circle r={29} fill="rgba(0,0,0,0.35)" stroke="rgba(255,255,255,0.12)" />
        <g transform={`rotate(${-g})`} opacity={0.35}>
          <rect x={-6} y={-18} width={12} height={36} rx={4} fill="none" stroke="#a3a3a3" strokeWidth={1.5} strokeDasharray="3 3" />
        </g>
        <g transform={`rotate(${-(l ?? 0)})`} style={{ transition: "transform 120ms linear" }}>
          <rect x={-6} y={-18} width={12} height={36} rx={4} fill="#111" stroke="#e5e5e5" strokeWidth={2} />
          <path d={preset === "spin" ? `M0,${-14 * spinDir} l-4,${5 * spinDir} h8 Z` : "M0,-14 l-4,5 h8 Z"} fill="#e5e5e5" />
        </g>
      </svg>
      <span className="font-mono text-xs text-white/80">
        {label} {l == null ? "–" : `${Math.round(l)}°`}
      </span>
    </div>
  );
}

export function WheelIndicator({ steeringRad, preset }: { steeringRad: readonly number[] | undefined; preset: Preset }) {
  const live = [steeringRad?.[0], steeringRad?.[1] ?? steeringRad?.[0]].map((a) => (a == null ? null : (a * 180) / Math.PI));
  const ghost = PRESET_WHEELS[preset];
  return (
    <div className="flex gap-3" role="img" aria-label={`Wheel angles: left ${live[0] == null ? "unknown" : Math.round(live[0])}, right ${live[1] == null ? "unknown" : Math.round(live[1])} degrees`}>
      <Wheel live={live[0] ?? null} ghost={ghost[0]} label="L" spinDir={1} preset={preset} />
      <Wheel live={live[1] ?? null} ghost={ghost[1]} label="R" spinDir={-1} preset={preset} />
    </div>
  );
}

/** Dead-man state of the driver. `motionOff`: the AGV has motion disabled (e.g. after an E-stop release), so it
 * does not move whatever the dead-man does; the pill says so instead of looking like a driver mistake. */
export function DeadmanPill({ held, source, active, motionOff = false }: { held: boolean; source: string; active: boolean; motionOff?: boolean }) {
  const blocked = active && motionOff;
  return (
    <div
      className={cn(
        "flex items-center gap-2 rounded-md border px-4 py-2 text-sm font-medium transition-colors",
        blocked
          ? "border-[#f59e0b]/70 bg-[#2a1d06]/85 text-[#fcd34d]"
          : held
            ? "border-[#22c55e]/70 bg-[#0f2a18]/85 text-[#bbf7d0]"
            : "border-white/15 bg-black/60 text-white/80",
      )}
      aria-live="polite"
      data-testid="deadman"
    >
      <Hand className="h-4 w-4" aria-hidden />
      {!active
        ? "No control: take control to drive"
        : blocked
          ? "Motion disabled: enable motion to drive"
          : held
            ? `Dead-man held (${source})`
            : "Dead-man released: AGV stopped"}
    </div>
  );
}
