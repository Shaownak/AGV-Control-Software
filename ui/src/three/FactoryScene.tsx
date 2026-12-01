// "Factory" floor style for the 3D views (UI.20/UI.21): polished concrete with expansion joints, epoxy production
// zones with yellow borders, painted AGV lane markings, a green pedestrian walkway with zebra crossings, loading docks
// with roller doors and hatched aprons, a glass office, CNC machines, assembly benches, fenced robot cells, conveyor
// lines, pallet racking, floor pallet bays, walls with a kick band and a steel column grid. Every kind of part is one
// instanced mesh (one draw call per material), built once from the layout (factory.ts).
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";

import type { RouteGraph } from "../generated/fleet_api";
import type { Rect } from "../map/mapData";
import type { FactoryLayout, Machine } from "./factory";

const WALL_H = 4;
const COLUMN_H = 5;
const BEAM_LEVELS = [0.12, 0.95, 1.8];
const RACK_H = 2.4;
const BAY_M = 1.8;
const MARK_W = 0.09;
const ARROW_EVERY_M = 3;
const DASH_M = 0.8;
const PAINT_Y = 0.004;

type Box = { p: [number, number, number]; s: [number, number, number]; r?: number };

/** Box from a map rectangle at a height range (map y -> three -z). */
function rbox([x0, y0, x1, y1]: Rect, h0: number, h1: number): Box {
  return { p: [(x0 + x1) / 2, (h0 + h1) / 2, -(y0 + y1) / 2], s: [Math.max(0.02, x1 - x0), Math.max(0.002, h1 - h0), Math.max(0.02, y1 - y0)] };
}

function paint(r: Rect, y = PAINT_Y): Box {
  return rbox(r, y - 0.001, y + 0.001);
}

function outline([x0, y0, x1, y1]: Rect, w: number, y = PAINT_Y): Box[] {
  return [paint([x0, y0, x1, y0 + w], y), paint([x0, y1 - w, x1, y1], y), paint([x0, y0, x0 + w, y1], y), paint([x1 - w, y0, x1, y1], y)];
}

function concreteTexture(dark: boolean): THREE.CanvasTexture {
  const size = 512;
  const c = document.createElement("canvas");
  c.width = size;
  c.height = size;
  const g = c.getContext("2d");
  if (g) {
    // A real hall floor is grey concrete whatever the UI theme; the dark theme only takes it down a little.
    const base = dark ? 142 : 196;
    g.fillStyle = `rgb(${base},${base},${base - 3})`;
    g.fillRect(0, 0, size, size);
    let seed = 7;
    const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    for (let i = 0; i < 90; i++) {
      const x = rnd() * size;
      const y = rnd() * size;
      const r = 20 + rnd() * 80;
      const d = (rnd() - 0.5) * 16;
      const grd = g.createRadialGradient(x, y, 0, x, y, r);
      const v = Math.max(0, Math.min(255, base + d));
      grd.addColorStop(0, `rgba(${v},${v},${v - 2},0.35)`);
      grd.addColorStop(1, `rgba(${v},${v},${v},0)`);
      g.fillStyle = grd;
      g.fillRect(x - r, y - r, r * 2, r * 2);
    }
    const img = g.getImageData(0, 0, size, size);
    for (let i = 0; i < img.data.length; i += 4) {
      const n = (rnd() - 0.5) * 11;
      img.data[i] = (img.data[i] ?? 0) + n;
      img.data[i + 1] = (img.data[i + 1] ?? 0) + n;
      img.data[i + 2] = (img.data[i + 2] ?? 0) + n;
    }
    g.putImageData(img, 0, 0);
  }
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}

/** Polished concrete floor with 5 m expansion joints, a little larger than the hall. */
export function ConcreteFloor({ extent, dark }: { extent: Rect; dark: boolean }) {
  const [x0, y0, x1, y1] = extent;
  const w = x1 - x0 + 8;
  const h = y1 - y0 + 8;
  const tex = useMemo(() => {
    const t = concreteTexture(dark);
    t.repeat.set(w / 6, h / 6);
    return t;
  }, [dark, w, h]);
  const joints = useMemo(() => {
    const pts: number[] = [];
    for (let x = Math.ceil(x0 / 5) * 5; x <= x1; x += 5) pts.push(x, 0.002, -y0, x, 0.002, -y1);
    for (let y = Math.ceil(y0 / 5) * 5; y <= y1; y += 5) pts.push(x0, 0.002, -y, x1, 0.002, -y);
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pts, 3));
    return g;
  }, [x0, y0, x1, y1]);
  return (
    <group>
      <mesh position={[(x0 + x1) / 2, 0, -(y0 + y1) / 2]} rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
        <planeGeometry args={[w, h]} />
        <meshStandardMaterial map={tex} roughness={0.55} metalness={0.05} envMapIntensity={0.6} />
      </mesh>
      <lineSegments geometry={joints}>
        <lineBasicMaterial color={dark ? "#4a4a48" : "#8f8f8a"} transparent opacity={0.6} />
      </lineSegments>
    </group>
  );
}

interface MatDef {
  color: string;
  roughness?: number;
  metalness?: number;
  emissive?: string;
  transparent?: number;
  shadow?: boolean;
  /** Painted floor decal: drawn above the floor without z-fighting. */
  decal?: boolean;
}

function Batch({ boxes, mat }: { boxes: Box[]; mat: MatDef }) {
  const ref = useRef<THREE.InstancedMesh>(null);
  useEffect(() => {
    const m = ref.current;
    if (!m) return;
    const mx = new THREE.Matrix4();
    const q = new THREE.Quaternion();
    const up = new THREE.Vector3(0, 1, 0);
    boxes.forEach((b, i) => {
      q.setFromAxisAngle(up, b.r ?? 0);
      mx.compose(new THREE.Vector3(...b.p), q, new THREE.Vector3(...b.s));
      m.setMatrixAt(i, mx);
    });
    m.instanceMatrix.needsUpdate = true;
    m.computeBoundingSphere();
  }, [boxes]);
  if (!boxes.length) return null;
  return (
    <instancedMesh ref={ref} args={[undefined, undefined, boxes.length]} castShadow={mat.shadow ?? !mat.decal} receiveShadow>
      <boxGeometry args={[1, 1, 1]} />
      <meshStandardMaterial
        color={mat.color}
        roughness={mat.roughness ?? 0.7}
        metalness={mat.metalness ?? 0.05}
        emissive={mat.emissive ?? "#000000"}
        emissiveIntensity={mat.emissive ? 1.2 : 0}
        transparent={mat.transparent != null}
        opacity={mat.transparent ?? 1}
        depthWrite={mat.transparent == null}
        polygonOffset={mat.decal}
        polygonOffsetFactor={mat.decal ? -2 : 0}
      />
    </instancedMesh>
  );
}

function strip(ax: number, ay: number, bx: number, by: number, offset: number, width: number): Box {
  const ang = Math.atan2(by - ay, bx - ax);
  const nx = -Math.sin(ang) * offset;
  const ny = Math.cos(ang) * offset;
  return { p: [(ax + bx) / 2 + nx, PAINT_Y + 0.001, -((ay + by) / 2 + ny)], s: [Math.hypot(bx - ax, by - ay), 0.002, width], r: ang };
}

/** All parts of the plant, grouped by material key. */
function buildParts(layout: FactoryLayout, graph: RouteGraph | null): Record<string, Box[]> {
  const P: Record<string, Box[]> = {};
  const add = (k: string, ...b: Box[]) => (P[k] ??= []).push(...b);

  // floor zones
  for (const z of layout.zones) {
    if (z.kind === "production") {
      add("epoxy", paint(z.rect, 0.002));
      add("yellowPaint", ...outline(z.rect, 0.1));
    } else {
      add("whitePaint", ...outline(z.rect, 0.06));
    }
  }
  // walkway + crossings
  for (const w of layout.walkways) {
    add("walkway", paint(w, 0.003));
    const [x0, y0, x1, y1] = w;
    const horiz = x1 - x0 > y1 - y0;
    if (horiz) add("whitePaint", paint([x0, y0, x1, y0 + 0.06]), paint([x0, y1 - 0.06, x1, y1]));
    else add("whitePaint", paint([x0, y0, x0 + 0.06, y1]), paint([x1 - 0.06, y0, x1, y1]));
  }
  for (const c of layout.crossings) {
    const [x0, y0, x1, y1] = c.rect;
    if (c.vertical) for (let x = x0 + 0.15; x + 0.3 <= x1; x += 0.6) add("whitePaint", paint([x, y0, x + 0.3, y1]));
    else for (let y = y0 + 0.15; y + 0.3 <= y1; y += 0.6) add("whitePaint", paint([x0, y, x1, y + 0.3]));
  }
  // docks: roller door, bumpers, leveler plate, hatched apron
  for (const d of layout.docks) {
    const [dx0, , dx1] = d.door;
    const [, ay0, , ay1] = d.apron;
    add("rollerDoor", rbox([dx0 + 0.2, ay0 - 0.35, dx1 - 0.2, ay0 - 0.05], 0, 3.2));
    for (let h = 0.4; h < 3.2; h += 0.4) add("doorSlat", rbox([dx0 + 0.2, ay0 - 0.04, dx1 - 0.2, ay0 - 0.02], h, h + 0.03));
    add("doorFrame", rbox([dx0, ay0 - 0.4, dx0 + 0.2, ay0], 0, 3.4), rbox([dx1 - 0.2, ay0 - 0.4, dx1, ay0], 0, 3.4), rbox([dx0, ay0 - 0.4, dx1, ay0], 3.2, 3.5));
    add("bumper", rbox([dx0 + 0.25, ay0, dx0 + 0.55, ay0 + 0.15], 0.6, 1.1), rbox([dx1 - 0.55, ay0, dx1 - 0.25, ay0 + 0.15], 0.6, 1.1));
    add("steelPlate", paint([dx0 + 0.6, ay0, dx1 - 0.6, ay0 + 1.8], 0.006));
    add("yellowPaint", ...outline(d.apron, 0.1));
    const [ax0, , ax1] = d.apron;
    for (let x = ax0 - (ay1 - ay0); x < ax1; x += 0.6) {
      // diagonal hatch inside the apron (clipped approximately by length)
      const sx = Math.max(ax0, x);
      const ex = Math.min(ax1, x + (ay1 - ay0));
      if (ex - sx > 0.2) add("yellowPaint", strip(sx, ay0 + 1.9 + (sx - x) * 0.5, ex, ay0 + 1.9 + (ex - x) * 0.5, 0, 0.08));
    }
  }
  // office: glass box with frames, desks
  if (layout.office) {
    const o = layout.office;
    const [x0, y0, x1, y1] = o;
    add("epoxyLight", paint(o, 0.003));
    add("glass", rbox([x0, y0, x1, y0 + 0.05], 0, 2.9), rbox([x0, y1 - 0.05, x1, y1], 0, 2.9), rbox([x0, y0, x0 + 0.05, y1], 0, 2.9), rbox([x1 - 0.05, y0, x1, y1], 0, 2.9));
    const frames: Box[] = [];
    for (let x = x0; x <= x1 + 0.01; x += (x1 - x0) / 6) frames.push(rbox([x - 0.04, y0 - 0.02, x + 0.04, y0 + 0.07], 0, 3), rbox([x - 0.04, y1 - 0.07, x + 0.04, y1 + 0.02], 0, 3));
    for (let y = y0; y <= y1 + 0.01; y += (y1 - y0) / 4) frames.push(rbox([x0 - 0.02, y - 0.04, x0 + 0.07, y + 0.04], 0, 3), rbox([x1 - 0.07, y - 0.04, x1 + 0.02, y + 0.04], 0, 3));
    frames.push(rbox([x0, y0, x1, y1], 2.95, 3.05));
    add("frame", ...frames);
    for (let i = 0; i < 3; i++) {
      const dx = x0 + 1 + i * ((x1 - x0 - 2) / 3);
      add("desk", rbox([dx, y0 + 1, dx + 1.6, y0 + 1.8], 0.72, 0.76));
      add("deskLeg", rbox([dx + 0.05, y0 + 1.05, dx + 0.12, y0 + 1.75], 0, 0.72), rbox([dx + 1.48, y0 + 1.05, dx + 1.55, y0 + 1.75], 0, 0.72));
      add("screen", rbox([dx + 0.5, y0 + 1.5, dx + 1.1, y0 + 1.54], 0.8, 1.15));
    }
  }
  // machines
  for (const m of layout.machines) addMachine(m, add);
  // floor pallet bays
  let k = 0;
  for (const r of layout.pallets) {
    k++;
    add("pallet", rbox(r, 0, 0.14));
    const layers = 1 + (k % 3);
    add("carton", rbox([r[0] + 0.05, r[1] + 0.05, r[2] - 0.05, r[3] - 0.05], 0.14, 0.14 + layers * 0.38));
    add("whitePaint", ...outline([r[0] - 0.1, r[1] - 0.1, r[2] + 0.1, r[3] + 0.1], 0.04));
  }
  // racking
  for (const [x0, y0, x1, y1] of layout.racks) {
    const along = x1 - x0 >= y1 - y0;
    const len = along ? x1 - x0 : y1 - y0;
    const depth = along ? y1 - y0 : x1 - x0;
    const bays = Math.max(1, Math.round(len / BAY_M));
    const bay = len / bays;
    const at = (u: number, v: number, h: number): [number, number, number] => (along ? [x0 + u, h, -(y0 + v)] : [x0 + v, h, -(y0 + u)]);
    const size = (su: number, sv: number, sh: number): [number, number, number] => (along ? [su, sh, sv] : [sv, sh, su]);
    for (let i = 0; i <= bays; i++) for (const v of [0.05, depth - 0.05]) add("upright", { p: at(i * bay, v, RACK_H / 2), s: size(0.08, 0.08, RACK_H) });
    for (const h of BEAM_LEVELS) {
      for (const v of [0.05, depth - 0.05]) add("beam", { p: at(len / 2, v, h + 0.06), s: size(len, 0.06, 0.1) });
      for (let i = 0; i < bays; i++) {
        k++;
        if ((k * 7) % 10 < 2) continue;
        const u = i * bay + bay / 2;
        add("pallet", { p: at(u, depth / 2, h + 0.18), s: size(bay * 0.8, depth * 0.85, 0.12) });
        const ch = 0.35 + ((k * 13) % 5) * 0.06;
        add("carton", { p: at(u, depth / 2, h + 0.24 + ch / 2), s: size(bay * 0.7, depth * 0.75, ch) });
      }
    }
  }
  // building
  for (const w of layout.walls) {
    add("wall", rbox(w, 0, WALL_H));
    add("kick", rbox([w[0] - 0.01, w[1] - 0.01, w[2] + 0.01, w[3] + 0.01], 0, 0.45));
  }
  for (const [x, y] of layout.columns) {
    add("column", rbox([x - 0.2, y - 0.2, x + 0.2, y + 0.2], 0, COLUMN_H));
    add("guard", rbox([x - 0.32, y - 0.32, x + 0.32, y + 0.32], 0, 1.0));
  }
  // AGV lane markings
  const nodes = new Map((graph?.nodes ?? []).map((n) => [n.id, n]));
  for (const l of graph?.lanes ?? []) {
    const a = nodes.get(l.from);
    const b = nodes.get(l.to);
    if (!a || !b) continue;
    const half = l.width_m / 2;
    add("yellowPaint", strip(a.x, a.y, b.x, b.y, half, MARK_W), strip(a.x, a.y, b.x, b.y, -half, MARK_W));
    const len = Math.hypot(b.x - a.x, b.y - a.y);
    const ux = (b.x - a.x) / len;
    const uy = (b.y - a.y) / len;
    if (l.direction === "one_way") {
      for (let t = ARROW_EVERY_M / 2; t < len - 0.5; t += ARROW_EVERY_M) {
        const cx = a.x + ux * t;
        const cy = a.y + uy * t;
        const s = Math.min(0.45, half * 0.5);
        for (const sgn of [1, -1]) add("whitePaint", strip(cx - ux * s - uy * s * 0.8 * sgn, cy - uy * s + ux * s * 0.8 * sgn, cx, cy, 0, 0.08));
      }
    } else {
      for (let t = 0; t < len; t += DASH_M * 2) {
        const t2 = Math.min(len, t + DASH_M);
        add("whitePaint", strip(a.x + ux * t, a.y + uy * t, a.x + ux * t2, a.y + uy * t2, 0, 0.07));
      }
    }
  }
  const box = (x: number, y: number, s: number, key: string) => add(key, ...outline([x - s, y - s, x + s, y + s], MARK_W, PAINT_Y + 0.001));
  for (const n of graph?.nodes ?? []) {
    if (n.type === "station") box(n.x, n.y, 0.55, "yellowPaint");
    else if (n.type === "charger") box(n.x, n.y, 0.5, "greenPaint");
    else if (n.type === "dock") box(n.x, n.y, 0.5, "whitePaint");
  }
  return P;
}

function addMachine(m: Machine, add: (k: string, ...b: Box[]) => void): void {
  const [x0, y0, x1, y1] = m.rect;
  const cx = (x0 + x1) / 2;
  const cy = (y0 + y1) / 2;
  const w = x1 - x0;
  const h = y1 - y0;
  switch (m.kind) {
    case "cnc": {
      // machining centre: enclosure, door window, control cabinet with screen, chip conveyor, stack light, hatch band
      const bw = Math.min(3.4, w - 1.6);
      const bd = Math.min(2.2, h - 1.2);
      const b: Rect = [cx - bw / 2 - 0.4, cy - bd / 2, cx + bw / 2 - 0.4, cy + bd / 2];
      add("machineWhite", rbox(b, 0, 2.3));
      add("machineDark", rbox([b[0] - 0.02, b[1] - 0.03, b[2] + 0.02, b[1]], 0, 0.35));
      add("window", rbox([cx - bw / 4 - 0.4, b[1] - 0.02, cx + bw / 4 - 0.4, b[1]], 0.9, 1.9));
      add("machineDark", rbox([b[2] + 0.15, cy - 0.35, b[2] + 0.85, cy + 0.35], 0, 1.9));
      add("screen", rbox([b[2] + 0.3, cy - 0.37, b[2] + 0.7, cy - 0.35], 1.25, 1.6));
      add("machineAccent", rbox([b[0] + 0.1, b[1] + 0.1, b[2] - 0.1, b[3] - 0.1], 2.3, 2.42));
      add("lightPole", rbox([b[2] - 0.15, b[3] - 0.15, b[2] - 0.08, b[3] - 0.08], 2.3, 2.9));
      add("lampGreen", rbox([b[2] - 0.2, b[3] - 0.2, b[2] - 0.03, b[3] - 0.03], 2.9, 3.05));
      hatchBand(m.rect, add);
      break;
    }
    case "assembly": {
      // two workbenches facing each other, tool walls, parts bins, a chair-height footrest
      for (const side of [-1, 1]) {
        const by = side < 0 ? y0 + 0.5 : y1 - 1.4;
        const bench: Rect = [x0 + 0.5, by, x1 - 0.5, by + 0.9];
        add("benchTop", rbox(bench, 0.86, 0.92));
        for (const lx of [bench[0] + 0.05, bench[2] - 0.1]) for (const ly of [bench[1] + 0.05, bench[3] - 0.1]) add("deskLeg", rbox([lx, ly, lx + 0.05, ly + 0.05], 0, 0.86));
        const back = side < 0 ? bench[1] : bench[3] - 0.04;
        add("toolBoard", rbox([bench[0], back, bench[2], back + 0.04], 0.92, 1.9));
        for (let x = bench[0] + 0.3; x < bench[2] - 0.3; x += 0.55) add(Math.round(x * 3) % 2 ? "binBlue" : "binRed", rbox([x, back + (side < 0 ? 0.05 : -0.3), x + 0.35, back + (side < 0 ? 0.3 : -0.05)], 1.25, 1.42));
        add("lampWarm", rbox([bench[0] + 0.3, back + (side < 0 ? 0.05 : -0.15), bench[2] - 0.3, back + (side < 0 ? 0.15 : -0.05)], 1.95, 2.0));
      }
      break;
    }
    case "robot": {
      // fenced robot cell: posts + mesh panels with a gate, robot arm on a plinth, a pallet with parts
      const f: Rect = [x0 + 0.3, y0 + 0.3, x1 - 0.3, y1 - 0.3];
      const posts: Box[] = [];
      const panels: Box[] = [];
      const step = 1.2;
      for (let x = f[0]; x <= f[2] + 0.01; x += (f[2] - f[0]) / Math.max(1, Math.round((f[2] - f[0]) / step))) posts.push(rbox([x - 0.04, f[1] - 0.04, x + 0.04, f[1] + 0.04], 0, 2), rbox([x - 0.04, f[3] - 0.04, x + 0.04, f[3] + 0.04], 0, 2));
      for (let y = f[1]; y <= f[3] + 0.01; y += (f[3] - f[1]) / Math.max(1, Math.round((f[3] - f[1]) / step))) posts.push(rbox([f[0] - 0.04, y - 0.04, f[0] + 0.04, y + 0.04], 0, 2), rbox([f[2] - 0.04, y - 0.04, f[2] + 0.04, y + 0.04], 0, 2));
      panels.push(rbox([f[0], f[1] - 0.01, f[0] + (f[2] - f[0]) * 0.6, f[1] + 0.01], 0.15, 1.95), rbox([f[0], f[3] - 0.01, f[2], f[3] + 0.01], 0.15, 1.95), rbox([f[0] - 0.01, f[1], f[0] + 0.01, f[3]], 0.15, 1.95), rbox([f[2] - 0.01, f[1], f[2] + 0.01, f[3]], 0.15, 1.95));
      add("fencePost", ...posts);
      add("fenceMesh", ...panels);
      add("machineDark", rbox([cx - 0.45, cy - 0.45, cx + 0.45, cy + 0.45], 0, 0.5));
      add("robotOrange", rbox([cx - 0.3, cy - 0.3, cx + 0.3, cy + 0.3], 0.5, 0.95));
      add("robotOrange", { p: [cx + 0.35, 1.25, -cy], s: [0.95, 0.22, 0.22], r: 0.5 });
      add("robotOrange", { p: [cx + 0.75, 1.0, -(cy + 0.25)], s: [0.7, 0.18, 0.18], r: -0.9 });
      add("machineDark", rbox([cx + 0.95, cy + 0.45, cx + 1.1, cy + 0.6], 0.65, 0.85));
      add("pallet", rbox([cx - 1.6, cy - 0.5, cx - 0.6, cy + 0.5], 0, 0.14));
      add("partsGrey", rbox([cx - 1.5, cy - 0.4, cx - 0.7, cy + 0.4], 0.14, 0.45));
      hatchBand([x0 + 0.05, y0 + 0.05, x1 - 0.05, y1 - 0.05], add);
      break;
    }
    case "conveyor": {
      // belt conveyor: frame, legs, dark belt, side rails, cartons on the belt, motor at the end
      const along = w >= h;
      const len = along ? w : h;
      const at = (u: number, v: number, hh: number): [number, number, number] => (along ? [x0 + u, hh, -(cy + v)] : [cx + v, hh, -(y0 + u)]);
      const size = (su: number, sv: number, sh: number): [number, number, number] => (along ? [su, sh, sv] : [sv, sh, su]);
      add("conveyorFrame", { p: at(len / 2, 0.42, 0.78), s: size(len, 0.06, 0.14) }, { p: at(len / 2, -0.42, 0.78), s: size(len, 0.06, 0.14) });
      add("belt", { p: at(len / 2, 0, 0.8), s: size(len - 0.1, 0.78, 0.04) });
      for (let u = 0.3; u < len; u += 1.5) for (const v of [0.4, -0.4]) add("deskLeg", { p: at(u, v, 0.38), s: size(0.06, 0.06, 0.76) });
      for (let u = 0.8; u < len - 0.6; u += 1.3) add("carton", { p: at(u, 0, 0.98), s: size(0.5, 0.45, 0.32) });
      add("machineDark", { p: at(len - 0.2, 0.62, 0.7), s: size(0.4, 0.3, 0.35) });
      break;
    }
  }
}

/** Yellow / black hazard band around a cell (alternating short strips). */
function hatchBand([x0, y0, x1, y1]: Rect, add: (k: string, ...b: Box[]) => void): void {
  const w = 0.16;
  let i = 0;
  const seg = (ax: number, ay: number, bx: number, by: number) => add(i++ % 2 ? "blackPaint" : "yellowPaint", paint([Math.min(ax, bx), Math.min(ay, by), Math.max(ax, bx), Math.max(ay, by)], PAINT_Y + 0.0005));
  for (let x = x0; x < x1; x += 0.4) {
    seg(x, y0, Math.min(x1, x + 0.4), y0 + w);
    seg(x, y1 - w, Math.min(x1, x + 0.4), y1);
  }
  for (let y = y0 + w; y < y1 - w; y += 0.4) {
    seg(x0, y, x0 + w, Math.min(y1 - w, y + 0.4));
    seg(x1 - w, y, x1, Math.min(y1 - w, y + 0.4));
  }
}

function materials(dark: boolean): Record<string, MatDef> {
  return {
    epoxy: { color: dark ? "#4d5a63" : "#9fb0ba", roughness: 0.35, decal: true },
    epoxyLight: { color: dark ? "#6b6f74" : "#d6d8db", roughness: 0.5, decal: true },
    walkway: { color: "#2f8a4f", roughness: 0.6, decal: true },
    yellowPaint: { color: "#f2c230", roughness: 0.6, decal: true },
    blackPaint: { color: "#1b1b1b", roughness: 0.6, decal: true },
    whitePaint: { color: "#f2f2f0", roughness: 0.6, decal: true },
    greenPaint: { color: "#22c55e", roughness: 0.6, decal: true },
    steelPlate: { color: "#5e6268", roughness: 0.4, metalness: 0.6, decal: true },
    rollerDoor: { color: "#a9afb6", roughness: 0.5, metalness: 0.4 },
    doorSlat: { color: "#8b9198", roughness: 0.5, metalness: 0.4, shadow: false },
    doorFrame: { color: "#f2c230", roughness: 0.6 },
    bumper: { color: "#111111", roughness: 0.95 },
    glass: { color: "#a9c7d6", roughness: 0.05, metalness: 0.1, transparent: 0.28, shadow: false },
    frame: { color: "#2b2e33", roughness: 0.5, metalness: 0.5 },
    desk: { color: "#e7e2d8", roughness: 0.6 },
    deskLeg: { color: "#6b7078", roughness: 0.4, metalness: 0.6 },
    screen: { color: "#0e1a24", roughness: 0.2, emissive: "#1e3a5a" },
    machineWhite: { color: "#e3e6e9", roughness: 0.45, metalness: 0.15 },
    machineDark: { color: "#2e3238", roughness: 0.5, metalness: 0.3 },
    machineAccent: { color: "#3b6ea8", roughness: 0.4, metalness: 0.3 },
    window: { color: "#16222c", roughness: 0.1, metalness: 0.3 },
    lightPole: { color: "#9ca3af", metalness: 0.6, roughness: 0.4 },
    lampGreen: { color: "#22c55e", emissive: "#22c55e" },
    lampWarm: { color: "#fff4d6", emissive: "#fff1c9", shadow: false },
    benchTop: { color: "#c9a36d", roughness: 0.7 },
    toolBoard: { color: "#4b5563", roughness: 0.8 },
    binBlue: { color: "#2563eb", roughness: 0.6 },
    binRed: { color: "#dc2626", roughness: 0.6 },
    fencePost: { color: "#f2c230", roughness: 0.5, metalness: 0.3 },
    fenceMesh: { color: "#3a3d42", roughness: 0.8, transparent: 0.45, shadow: false },
    robotOrange: { color: "#f97316", roughness: 0.4, metalness: 0.2 },
    partsGrey: { color: "#9ca3af", roughness: 0.4, metalness: 0.6 },
    conveyorFrame: { color: "#9aa1a9", roughness: 0.4, metalness: 0.6 },
    belt: { color: "#1f2328", roughness: 0.9 },
    pallet: { color: "#a07a4f", roughness: 0.9, shadow: false },
    carton: { color: "#b88a55", roughness: 0.95 },
    upright: { color: "#1f4e8c", roughness: 0.45, metalness: 0.4 },
    beam: { color: "#e8731a", roughness: 0.5, metalness: 0.3 },
    wall: { color: dark ? "#8a8c90" : "#d9d9d6", roughness: 0.9 },
    kick: { color: "#2a2a2a", roughness: 0.8, shadow: false },
    column: { color: "#6b6f75", roughness: 0.5, metalness: 0.5 },
    guard: { color: "#f2c230", roughness: 0.6 },
  };
}

/** The whole factory dressing for a layout. */
export function FactoryFloor({ layout, graph, dark }: { layout: FactoryLayout; graph: RouteGraph | null; dark: boolean }) {
  const parts = useMemo(() => buildParts(layout, graph), [layout, graph]);
  const mats = useMemo(() => materials(dark), [dark]);
  return (
    <group>
      <ConcreteFloor extent={layout.extent} dark={dark} />
      {Object.entries(parts).map(([k, boxes]) => {
        const mat = mats[k];
        return mat ? <Batch key={k} boxes={boxes} mat={mat} /> : null;
      })}
    </group>
  );
}
