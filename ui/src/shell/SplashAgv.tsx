// The boot-splash AGV: an isometric drawing of our 600 x 450 mm two-level body that first draws itself as a wireframe,
// then fills in shaded and lights its LED strip and signal tower (pure SVG + CSS: no 3D engine at cold start).
const S = 0.42; // px per mm
const COS = Math.cos(Math.PI / 6);

function iso(x: number, y: number, z: number): [number, number] {
  return [200 + (x - y) * COS * S, 150 + (x + y) * 0.5 * S - z * S];
}

function poly(pts: [number, number, number][]): string {
  return pts.map((p) => iso(...p).map((v) => v.toFixed(1)).join(",")).join(" ");
}

interface Box {
  x0: number;
  x1: number;
  y0: number;
  y1: number;
  z0: number;
  z1: number;
}

function faces(b: Box) {
  return {
    top: poly([[b.x0, b.y0, b.z1], [b.x1, b.y0, b.z1], [b.x1, b.y1, b.z1], [b.x0, b.y1, b.z1]]),
    right: poly([[b.x1, b.y0, b.z0], [b.x1, b.y1, b.z0], [b.x1, b.y1, b.z1], [b.x1, b.y0, b.z1]]),
    left: poly([[b.x0, b.y1, b.z0], [b.x1, b.y1, b.z0], [b.x1, b.y1, b.z1], [b.x0, b.y1, b.z1]]),
  };
}

const CHASSIS: Box = { x0: 0, x1: 600, y0: 0, y1: 450, z0: 70, z1: 250 };
const DECK: Box = { x0: -12, x1: 612, y0: -12, y1: 462, z0: 250, z1: 282 };
const MAT: Box = { x0: 40, x1: 560, y0: 40, y1: 410, z0: 282, z1: 288 };
const TOWER: Box = { x0: 20, x1: 52, y0: 20, y1: 52, z0: 288, z1: 470 };

export function SplashAgv({ lit }: { lit: boolean }) {
  const c = faces(CHASSIS);
  const d = faces(DECK);
  const m = faces(MAT);
  const t = faces(TOWER);
  const [lx0, ly0] = iso(600, 0, 140);
  const [lx1, ly1] = iso(600, 450, 140);
  const [lx2, ly2] = iso(0, 450, 140);
  const led = `M${lx0},${ly0} L${lx1},${ly1} L${lx2},${ly2}`;
  const [hx0, hy0] = iso(612, -12, 266);
  const [hx1, hy1] = iso(612, 462, 266);
  const [hx2, hy2] = iso(-12, 462, 266);
  const hazard = `M${hx0},${hy0} L${hx1},${hy1} L${hx2},${hy2}`;
  const [wx, wy] = iso(600, 225, 70);
  const [lidarX, lidarY] = iso(300, 450, 120);
  const [towerX, towerY] = iso(36, 36, 450);
  const [shadowX, shadowY] = iso(300, 225, 0);
  return (
    <svg
      viewBox="-50 -80 500 440"
      overflow="visible"
      className="fcs-splash-agv aspect-[500/440] h-[clamp(170px,30vh,250px)]"
      aria-hidden
    >
      <defs>
        <linearGradient id="sp-top" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#3a3a3a" />
          <stop offset="1" stopColor="#262626" />
        </linearGradient>
        <linearGradient id="sp-right" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#2a2a2a" />
          <stop offset="1" stopColor="#161616" />
        </linearGradient>
        <linearGradient id="sp-left" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#1f1f1f" />
          <stop offset="1" stopColor="#111111" />
        </linearGradient>
        <pattern id="sp-hazard" width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <rect width="5" height="10" fill="#facc15" />
          <rect x="5" width="5" height="10" fill="#111" />
        </pattern>
        <filter id="sp-glow" x="-50%" y="-50%" width="200%" height="200%">
          <feGaussianBlur stdDeviation="3" result="b" />
          <feMerge>
            <feMergeNode in="b" />
            <feMergeNode in="SourceGraphic" />
          </feMerge>
        </filter>
      </defs>
      <ellipse cx={shadowX} cy={shadowY + 6} rx="150" ry="52" fill="#000" opacity="0.5" className="fcs-sp-fill" />
      <g className="fcs-sp-fill">
        <polygon points={c.right} fill="url(#sp-right)" />
        <polygon points={c.left} fill="url(#sp-left)" />
        <polygon points={d.right} fill="#3d3d3d" />
        <polygon points={d.left} fill="#2c2c2c" />
        <polygon points={d.top} fill="url(#sp-top)" />
        <polygon points={m.top} fill="#141414" />
        <polygon points={t.right} fill="#2a2a2a" />
        <polygon points={t.left} fill="#1d1d1d" />
        <ellipse cx={wx} cy={wy - 4} rx="20" ry="26" fill="#0b0d10" stroke="#3d3d3d" />
        <ellipse cx={lidarX} cy={lidarY} rx="16" ry="7" fill="#101010" stroke="#3d3d3d" />
        <path d={hazard} stroke="url(#sp-hazard)" strokeWidth="5" fill="none" />
      </g>
      <g className="fcs-sp-wire" fill="none" stroke="#d4d4d4" strokeWidth="1" strokeLinejoin="round">
        {[c.right, c.left, d.right, d.left, d.top, m.top, t.right, t.left].map((p, i) => (
          <polygon key={i} points={p} pathLength={1} style={{ animationDelay: `${i * 70}ms` }} />
        ))}
      </g>
      <path d={led} stroke={lit ? "#22c55e" : "#262626"} strokeWidth="3" fill="none" filter={lit ? "url(#sp-glow)" : undefined} className="transition-[stroke] duration-500" />
      <ellipse cx={lidarX} cy={lidarY - 2} rx="10" ry="4" fill={lit ? "#ef4444" : "#262626"} opacity={lit ? 0.85 : 1} className="fcs-sp-lidar" />
      <circle cx={towerX} cy={towerY} r="7" fill={lit ? "#22c55e" : "#262626"} filter={lit ? "url(#sp-glow)" : undefined} className="transition-[fill] duration-500" />
    </svg>
  );
}
