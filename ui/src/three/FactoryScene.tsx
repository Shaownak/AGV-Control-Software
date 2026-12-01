// "Factory" floor style for the 3D views (UI.20): polished concrete with expansion joints, painted floor markings
// (yellow lane edges, white direction arrows / centre dashes, station and charger boxes), pallet racking with cartons,
// building walls with a kick band, steel columns with yellow guards. Built from the real map (factory.ts) or, without
// one, a synthetic hall. Everything is instanced or a single mesh per kind: a handful of draw calls.
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";

import type { RouteGraph } from "../generated/fleet_api";
import type { Rect } from "../map/mapData";
import type { FactoryLayout } from "./factory";

const WALL_H = 3.2;
const COLUMN_H = 4.5;
const BEAM_LEVELS = [0.12, 0.95, 1.8];
const RACK_H = 2.4;
const BAY_M = 1.8;
const MARK_W = 0.09;
const ARROW_EVERY_M = 3;
const DASH_M = 0.8;

function concreteTexture(dark: boolean): THREE.CanvasTexture {
  const size = 512;
  const c = document.createElement("canvas");
  c.width = size;
  c.height = size;
  const g = c.getContext("2d");
  if (g) {
    // A real hall floor is grey concrete whatever the UI theme; the dark theme only takes it down a little.
    const base = dark ? 112 : 192;
    g.fillStyle = `rgb(${base},${base},${base - 3})`;
    g.fillRect(0, 0, size, size);
    // soft trowel blotches
    let seed = 7;
    const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    for (let i = 0; i < 90; i++) {
      const x = rnd() * size;
      const y = rnd() * size;
      const r = 20 + rnd() * 80;
      const d = (rnd() - 0.5) * (dark ? 14 : 18);
      const grd = g.createRadialGradient(x, y, 0, x, y, r);
      const v = Math.max(0, Math.min(255, base + d));
      grd.addColorStop(0, `rgba(${v},${v},${v - 2},0.35)`);
      grd.addColorStop(1, `rgba(${v},${v},${v},0)`);
      g.fillStyle = grd;
      g.fillRect(x - r, y - r, r * 2, r * 2);
    }
    // aggregate speckle
    const img = g.getImageData(0, 0, size, size);
    for (let i = 0; i < img.data.length; i += 4) {
      const n = (rnd() - 0.5) * (dark ? 10 : 12);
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

function Instanced({ boxes, color, roughness = 0.6, metalness = 0.1, castShadow = true }: {
  boxes: { p: [number, number, number]; s: [number, number, number] }[];
  color: string;
  roughness?: number;
  metalness?: number;
  castShadow?: boolean;
}) {
  const ref = useRef<THREE.InstancedMesh>(null);
  useEffect(() => {
    const m = ref.current;
    if (!m) return;
    const mat = new THREE.Matrix4();
    boxes.forEach((b, i) => {
      mat.compose(new THREE.Vector3(...b.p), new THREE.Quaternion(), new THREE.Vector3(...b.s));
      m.setMatrixAt(i, mat);
    });
    m.instanceMatrix.needsUpdate = true;
    m.computeBoundingSphere();
  }, [boxes]);
  if (!boxes.length) return null;
  return (
    <instancedMesh ref={ref} args={[undefined, undefined, boxes.length]} castShadow={castShadow} receiveShadow>
      <boxGeometry args={[1, 1, 1]} />
      <meshStandardMaterial color={color} roughness={roughness} metalness={metalness} />
    </instancedMesh>
  );
}

type Box = { p: [number, number, number]; s: [number, number, number] };

/** Pallet racking: blue uprights, orange beams on three levels, wooden pallets with cartons (deterministic fill). */
export function Racking({ racks }: { racks: Rect[] }) {
  const parts = useMemo(() => {
    const uprights: Box[] = [];
    const beams: Box[] = [];
    const pallets: Box[] = [];
    const cartons: Box[] = [];
    let k = 0;
    for (const [x0, y0, x1, y1] of racks) {
      const along = x1 - x0 >= y1 - y0;
      const len = along ? x1 - x0 : y1 - y0;
      const depth = along ? y1 - y0 : x1 - x0;
      const bays = Math.max(1, Math.round(len / BAY_M));
      const bay = len / bays;
      const at = (u: number, v: number, h: number): [number, number, number] => (along ? [x0 + u, h, -(y0 + v)] : [x0 + v, h, -(y0 + u)]);
      const size = (su: number, sv: number, sh: number): [number, number, number] => (along ? [su, sh, sv] : [sv, sh, su]);
      for (let i = 0; i <= bays; i++) {
        for (const v of [0.05, depth - 0.05]) uprights.push({ p: at(i * bay, v, RACK_H / 2), s: size(0.08, 0.08, RACK_H) });
      }
      for (const h of BEAM_LEVELS) {
        for (const v of [0.05, depth - 0.05]) beams.push({ p: at(len / 2, v, h + 0.06), s: size(len, 0.06, 0.1) });
        for (let i = 0; i < bays; i++) {
          k++;
          if ((k * 7) % 10 < 2) continue; // some empty slots
          const u = i * bay + bay / 2;
          pallets.push({ p: at(u, depth / 2, h + 0.18), s: size(bay * 0.8, depth * 0.85, 0.12) });
          const ch = 0.35 + ((k * 13) % 5) * 0.06;
          cartons.push({ p: at(u, depth / 2, h + 0.24 + ch / 2), s: size(bay * 0.7, depth * 0.75, ch) });
        }
      }
    }
    return { uprights, beams, pallets, cartons };
  }, [racks]);
  return (
    <group>
      <Instanced boxes={parts.uprights} color="#1f4e8c" metalness={0.4} roughness={0.45} />
      <Instanced boxes={parts.beams} color="#e8731a" metalness={0.3} roughness={0.5} />
      <Instanced boxes={parts.pallets} color="#a07a4f" roughness={0.9} castShadow={false} />
      <Instanced boxes={parts.cartons} color="#b88a55" roughness={0.95} />
    </group>
  );
}

/** Building walls (with a dark kick band) and steel columns with yellow guards. */
export function Building({ walls, columns, dark }: { walls: Rect[]; columns: [number, number][]; dark: boolean }) {
  const parts = useMemo(() => {
    const wall: Box[] = walls.map(([x0, y0, x1, y1]) => ({ p: [(x0 + x1) / 2, WALL_H / 2, -(y0 + y1) / 2], s: [Math.max(0.12, x1 - x0), WALL_H, Math.max(0.12, y1 - y0)] }));
    const kick: Box[] = walls.map(([x0, y0, x1, y1]) => ({ p: [(x0 + x1) / 2, 0.2, -(y0 + y1) / 2], s: [Math.max(0.12, x1 - x0) + 0.02, 0.4, Math.max(0.12, y1 - y0) + 0.02] }));
    const col: Box[] = columns.map(([x, y]) => ({ p: [x, COLUMN_H / 2, -y], s: [0.35, COLUMN_H, 0.35] }));
    const guard: Box[] = columns.map(([x, y]) => ({ p: [x, 0.5, -y], s: [0.5, 1.0, 0.5] }));
    return { wall, kick, col, guard };
  }, [walls, columns]);
  return (
    <group>
      <Instanced boxes={parts.wall} color={dark ? "#8a8c90" : "#d9d9d6"} roughness={0.9} />
      <Instanced boxes={parts.kick} color="#2a2a2a" roughness={0.8} castShadow={false} />
      <Instanced boxes={parts.col} color="#6b6f75" metalness={0.5} roughness={0.5} />
      <Instanced boxes={parts.guard} color="#f2c230" roughness={0.6} />
    </group>
  );
}

function strip(ax: number, ay: number, bx: number, by: number, offset: number, width: number): Box & { rot: number } {
  const ang = Math.atan2(by - ay, bx - ax);
  const nx = -Math.sin(ang) * offset;
  const ny = Math.cos(ang) * offset;
  return { p: [(ax + bx) / 2 + nx, 0.004, -((ay + by) / 2 + ny)], s: [Math.hypot(bx - ax, by - ay), 0.002, width], rot: ang };
}

function Strips({ strips, color }: { strips: (Box & { rot: number })[]; color: string }) {
  const ref = useRef<THREE.InstancedMesh>(null);
  useEffect(() => {
    const m = ref.current;
    if (!m) return;
    const mat = new THREE.Matrix4();
    const q = new THREE.Quaternion();
    strips.forEach((b, i) => {
      q.setFromAxisAngle(new THREE.Vector3(0, 1, 0), b.rot);
      mat.compose(new THREE.Vector3(...b.p), q, new THREE.Vector3(...b.s));
      m.setMatrixAt(i, mat);
    });
    m.instanceMatrix.needsUpdate = true;
    m.computeBoundingSphere();
  }, [strips]);
  if (!strips.length) return null;
  return (
    <instancedMesh ref={ref} args={[undefined, undefined, strips.length]} receiveShadow>
      <boxGeometry args={[1, 1, 1]} />
      <meshStandardMaterial color={color} roughness={0.7} polygonOffset polygonOffsetFactor={-2} />
    </instancedMesh>
  );
}

/** Painted floor markings from the route graph: yellow lane edges, white arrows (one-way) or centre dashes (two-way),
 * station boxes in yellow, chargers in green, docks in white. */
export function FloorMarkings({ graph }: { graph: RouteGraph | null }) {
  const m = useMemo(() => {
    const yellow: (Box & { rot: number })[] = [];
    const white: (Box & { rot: number })[] = [];
    const green: (Box & { rot: number })[] = [];
    const nodes = new Map((graph?.nodes ?? []).map((n) => [n.id, n]));
    for (const l of graph?.lanes ?? []) {
      const a = nodes.get(l.from);
      const b = nodes.get(l.to);
      if (!a || !b) continue;
      const half = l.width_m / 2;
      yellow.push(strip(a.x, a.y, b.x, b.y, half, MARK_W), strip(a.x, a.y, b.x, b.y, -half, MARK_W));
      const len = Math.hypot(b.x - a.x, b.y - a.y);
      const ux = (b.x - a.x) / len;
      const uy = (b.y - a.y) / len;
      if (l.direction === "one_way") {
        for (let t = ARROW_EVERY_M / 2; t < len - 0.5; t += ARROW_EVERY_M) {
          const cx = a.x + ux * t;
          const cy = a.y + uy * t;
          const s = Math.min(0.45, half * 0.5);
          // chevron: two short strips meeting at the tip
          for (const sgn of [1, -1]) {
            const bx = cx - ux * s + -uy * s * 0.8 * sgn;
            const by = cy - uy * s + ux * s * 0.8 * sgn;
            white.push(strip(bx, by, cx, cy, 0, 0.08));
          }
        }
      } else {
        for (let t = 0; t < len; t += DASH_M * 2) {
          const t2 = Math.min(len, t + DASH_M);
          white.push(strip(a.x + ux * t, a.y + uy * t, a.x + ux * t2, a.y + uy * t2, 0, 0.07));
        }
      }
    }
    const box = (x: number, y: number, s: number, out: typeof yellow) => {
      out.push(strip(x - s, y - s, x + s, y - s, 0, MARK_W), strip(x - s, y + s, x + s, y + s, 0, MARK_W), strip(x - s, y - s, x - s, y + s, 0, MARK_W), strip(x + s, y - s, x + s, y + s, 0, MARK_W));
    };
    for (const n of graph?.nodes ?? []) {
      if (n.type === "station") box(n.x, n.y, 0.55, yellow);
      else if (n.type === "charger") box(n.x, n.y, 0.5, green);
      else if (n.type === "dock") box(n.x, n.y, 0.5, white);
    }
    return { yellow, white, green };
  }, [graph]);
  return (
    <group>
      <Strips strips={m.yellow} color="#f2c230" />
      <Strips strips={m.white} color="#f2f2f0" />
      <Strips strips={m.green} color="#22c55e" />
    </group>
  );
}

/** The whole factory dressing for a layout. */
export function FactoryFloor({ layout, graph, dark }: { layout: FactoryLayout; graph: RouteGraph | null; dark: boolean }) {
  return (
    <group>
      <ConcreteFloor extent={layout.extent} dark={dark} />
      <FloorMarkings graph={graph} />
      <Racking racks={layout.racks} />
      <Building walls={layout.walls} columns={layout.columns} dark={dark} />
    </group>
  );
}
