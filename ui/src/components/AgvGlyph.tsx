// Top view of our AGV (600 x 450 mm body, two side hub wheels, four casters, LiDAR at the front, LED strip in the
// state colour). Used on cards and in the cockpit; rotates with the heading when `theta` is given.
import { STATUS_HEX } from "../design-system/tokens";
import type { Tone } from "../status";

export function AgvGlyph({ tone, size = 44, theta, steering, className }: {
  tone: Tone;
  size?: number;
  /** Heading (rad, ROS: CCW from +x). The glyph's front points right at 0. */
  theta?: number;
  /** Steering angles of the two hub wheels (rad). */
  steering?: readonly number[];
  className?: string;
}) {
  const c = STATUS_HEX[tone];
  const rot = theta != null ? (-theta * 180) / Math.PI : -90;
  const w0 = ((steering?.[0] ?? 0) * -180) / Math.PI;
  const w1 = ((steering?.[1] ?? steering?.[0] ?? 0) * -180) / Math.PI;
  return (
    <svg viewBox="-36 -36 72 72" width={size} height={size} className={className} aria-hidden>
      <defs>
        <radialGradient id={`glow-${tone}`}>
          <stop offset="0" stopColor={c} stopOpacity="0.35" />
          <stop offset="1" stopColor={c} stopOpacity="0" />
        </radialGradient>
      </defs>
      <circle r="34" fill={`url(#glow-${tone})`} />
      <g transform={`rotate(${rot})`} style={{ transition: "transform 200ms linear" }}>
        {/* body 60 x 45 */}
        <rect x="-30" y="-22.5" width="60" height="45" rx="5" fill="#334155" stroke={c} strokeWidth="2.5" />
        <rect x="-25" y="-17.5" width="50" height="35" rx="3" fill="#1e293b" />
        {/* hub wheels at the side midpoints, steering */}
        <rect x="-7" y="-26" width="14" height="6" rx="2" fill="#0a0c10" stroke="#556" strokeWidth="0.8" transform={`rotate(${w0} 0 -23)`} />
        <rect x="-7" y="20" width="14" height="6" rx="2" fill="#0a0c10" stroke="#556" strokeWidth="0.8" transform={`rotate(${w1} 0 23)`} />
        {/* casters */}
        {[[-24, -17], [24, -17], [-24, 17], [24, 17]].map(([x, y]) => (
          <circle key={`${x}${y}`} cx={x} cy={y} r="2.2" fill="#334" />
        ))}
        {/* LiDAR at the front, cameras */}
        <circle cx="22" cy="0" r="4.5" fill="#0b0d10" stroke={c} strokeWidth="1" />
        <rect x="27" y="-12" width="3" height="5" rx="1" fill="#9aa8bd" />
        <rect x="27" y="7" width="3" height="5" rx="1" fill="#9aa8bd" />
        {/* signal tower */}
        <circle cx="-22" cy="-14" r="3" fill={c} />
      </g>
    </svg>
  );
}
