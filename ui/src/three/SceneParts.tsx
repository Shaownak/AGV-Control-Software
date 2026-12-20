// Building blocks of the fleet digital twin: floor + extruded walls from the occupancy map, glowing lanes with
// flowing chevrons, labelled pads, lock-zone volumes, overtaking corridors, planned-path ribbons and the LiDAR field.
import { Line } from "@react-three/drei";
import { useFrame } from "@react-three/fiber";
import { memo, useEffect, useMemo, useRef } from "react";
import * as THREE from "three";

import { useTelemetry } from "../api/telemetry";
import type { RouteGraph, RouteLane, RouteNode } from "../generated/fleet_api";
import { mergeRects, type OccGrid, type Rect } from "../map/mapData";
import { scanPoints } from "../map/transform";

/** Map (x, y) to three.js (x, -y) on the floor. */
export const toScene = (x: number, y: number, h = 0): [number, number, number] => [x, h, -y];

export const WALL_H = 0.9;

const spriteCache = new Map<string, THREE.SpriteMaterial>();

/** Text label drawn into a canvas texture (one draw call, no DOM): for the many static labels of the floor. */
export function TextSprite({ text, color = "#9aa8bd", bg = "rgba(18,18,18,0.85)", position, height = 0.026 }: {
  text: string;
  color?: string;
  bg?: string;
  position: [number, number, number];
  /** Screen-space height (fraction of the viewport). */
  height?: number;
}) {
  const key = `${text}|${color}|${bg}`;
  let mat = spriteCache.get(key);
  if (!mat) {
    const font = 28;
    const c = document.createElement("canvas");
    const g = c.getContext("2d");
    const pad = 14;
    let w = 160;
    if (g) {
      g.font = `600 ${font}px "Geist Mono Variable", monospace`;
      w = Math.ceil(g.measureText(text).width) + pad * 2;
    }
    c.width = w;
    c.height = font + pad;
    if (g) {
      g.fillStyle = bg;
      g.beginPath();
      g.roundRect(0, 0, c.width, c.height, 10);
      g.fill();
      g.font = `600 ${font}px "Geist Mono Variable", monospace`;
      g.fillStyle = color;
      g.textBaseline = "middle";
      g.fillText(text, pad, c.height / 2 + 1);
    }
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = 4;
    mat = new THREE.SpriteMaterial({ map: tex, sizeAttenuation: false, depthWrite: false, transparent: true });
    mat.userData.aspect = c.width / c.height;
    spriteCache.set(key, mat);
  }
  const aspect = (mat.userData.aspect as number | undefined) ?? 4;
  return <sprite material={mat} position={position} scale={[height * aspect, height, 1]} renderOrder={5} />;
}

/** `measured`: brighter, so the walls the LiDAR saw stand out from the scanned floor. */
export const Walls = memo(function Walls({ grid, dark, measured = false }: { grid: OccGrid; dark: boolean; measured?: boolean }) {
  const rects = useMemo(() => mergeRects(grid), [grid]);
  const ref = useRef<THREE.InstancedMesh>(null);
  useEffect(() => {
    const mesh = ref.current;
    if (!mesh) return;
    const m = new THREE.Matrix4();
    rects.forEach(([x0, y0, x1, y1], i) => {
      m.compose(
        new THREE.Vector3((x0 + x1) / 2, WALL_H / 2, -(y0 + y1) / 2),
        new THREE.Quaternion(),
        new THREE.Vector3(Math.max(0.05, x1 - x0), WALL_H, Math.max(0.05, y1 - y0)),
      );
      mesh.setMatrixAt(i, m);
    });
    mesh.instanceMatrix.needsUpdate = true;
    mesh.computeBoundingSphere();
  }, [rects]);
  return (
    <instancedMesh ref={ref} args={[undefined, undefined, rects.length]} castShadow receiveShadow>
      <boxGeometry args={[1, 1, 1]} />
      <meshStandardMaterial color={measured ? (dark ? "#9aa0aa" : "#70747c") : dark ? "#2b2b2b" : "#c8c8cc"} roughness={0.8} metalness={0.1} />
    </instancedMesh>
  );
});

/** Floor the LiDAR has scanned, exactly where it was free; unexplored space stays empty. */
export const ScannedFloor = memo(function ScannedFloor({ grid, dark }: { grid: OccGrid; dark: boolean }) {
  const { w, h, cell, free, meta } = grid;
  const tex = useMemo(() => {
    const px = new Uint8Array(w * h * 4);
    const v = dark ? 74 : 255;
    // DataTexture row 0 is the bottom, the grid's row 0 is the top.
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (free[y * w + x]) px.set([v, v, v + (dark ? 4 : 0), 255], ((h - 1 - y) * w + x) * 4);
    const t = new THREE.DataTexture(px, w, h);
    t.colorSpace = THREE.SRGBColorSpace;
    t.needsUpdate = true;
    return t;
  }, [w, h, free, dark]);
  useEffect(() => () => tex.dispose(), [tex]);
  // The grid hangs from the top edge of the map (its last row / column may reach past the image).
  const top = meta.origin.y + meta.height * meta.resolution_m;
  return (
    <mesh position={[meta.origin.x + (w * cell) / 2, 0.003, -(top - (h * cell) / 2)]} rotation={[-Math.PI / 2, 0, 0]} scale={[w * cell, h * cell, 1]} receiveShadow>
      <planeGeometry args={[1, 1]} />
      <meshStandardMaterial map={tex} alphaTest={0.5} roughness={0.95} metalness={0} />
    </mesh>
  );
});

/** Where the mapping AGV has driven. */
export function Trail({ agvId, color }: { agvId: number; color: string }) {
  const trail = useTelemetry((s) => s.trails[agvId]);
  const pts = useMemo(() => (trail ?? []).map(([x, y]) => new THREE.Vector3(x, 0.025, -y)), [trail]);
  if (pts.length < 2) return null;
  return <Line points={pts} color={color} lineWidth={2.5} transparent opacity={0.85} depthWrite={false} toneMapped={false} />;
}

/** Free floor area of the map (slightly lighter than the void around it). */
export function MapFloor({ extent, dark }: { extent: Rect; dark: boolean }) {
  const [x0, y0, x1, y1] = extent;
  return (
    <mesh position={[(x0 + x1) / 2, 0.001, -(y0 + y1) / 2]} rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
      <planeGeometry args={[x1 - x0, y1 - y0]} />
      <meshStandardMaterial color={dark ? "#111111" : "#fafafa"} roughness={0.95} metalness={0} />
    </mesh>
  );
}

// --- lanes ---------------------------------------------------------------------------------------------------------

const laneVertex = /* glsl */ `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;
const laneFragment = /* glsl */ `
  uniform float uTime;
  uniform float uLen;
  uniform float uOneWay;
  uniform vec3 uColor;
  uniform float uOpacity;
  varying vec2 vUv;
  void main() {
    float y = abs(vUv.y - 0.5) * 2.0;
    float core = 1.0 - smoothstep(0.0, 0.22, y);
    float along = vUv.x * uLen;
    float chev = 0.0;
    if (uOneWay > 0.5) {
      float f = fract((along - uTime * 0.9) / 0.9 - y * 0.32);
      chev = smoothstep(0.0, 0.06, f) * (1.0 - smoothstep(0.16, 0.24, f)) * (1.0 - y * 0.6);
    } else {
      chev = step(0.55, fract(along / 1.1)) * (1.0 - smoothstep(0.3, 0.5, y));
    }
    float a = core * 0.35 + chev * 0.85;
    gl_FragColor = vec4(uColor * (0.7 + chev * 0.8), a * uOpacity);
  }
`;

interface LaneGeo {
  lane: RouteLane;
  a: RouteNode;
  b: RouteNode;
  len: number;
  mid: [number, number];
  angle: number;
}

export function laneGeometry(graph: RouteGraph | null): LaneGeo[] {
  if (!graph) return [];
  const nodes = new Map((graph.nodes ?? []).map((n) => [n.id, n]));
  return (graph.lanes ?? []).flatMap((lane) => {
    const a = nodes.get(lane.from);
    const b = nodes.get(lane.to);
    if (!a || !b) return [];
    const len = Math.hypot(b.x - a.x, b.y - a.y);
    if (len < 1e-3) return [];
    return [{ lane, a, b, len, mid: [(a.x + b.x) / 2, (a.y + b.y) / 2] as [number, number], angle: Math.atan2(b.y - a.y, b.x - a.x) }];
  });
}

function LaneRibbon({ g, color, time, opacity, dark }: { g: LaneGeo; color: THREE.Color; time: { value: number }; opacity: number; dark: boolean }) {
  const mat = useMemo(
    () =>
      new THREE.ShaderMaterial({
        vertexShader: laneVertex,
        fragmentShader: laneFragment,
        transparent: true,
        depthWrite: false,
        // Additive glow reads on black; on a light floor it would vanish, so the light theme blends normally.
        blending: dark ? THREE.AdditiveBlending : THREE.NormalBlending,
        uniforms: {
          uTime: time,
          uLen: { value: g.len },
          uOneWay: { value: g.lane.direction === "one_way" ? 1 : 0 },
          uColor: { value: color },
          uOpacity: { value: opacity },
        },
      }),
    [g, color, time, opacity, dark],
  );
  const ribbonW = Math.min(0.5, Math.max(0.22, g.lane.width_m * 0.22));
  return (
    <group position={toScene(g.mid[0], g.mid[1], 0.006)} rotation={[0, g.angle, 0]}>
      {/* faint full lane width band */}
      <mesh rotation={[-Math.PI / 2, 0, 0]}>
        <planeGeometry args={[g.len, g.lane.width_m]} />
        <meshBasicMaterial color={color} transparent opacity={dark ? 0.035 : 0.05} depthWrite={false} />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.002, 0]} material={mat}>
        <planeGeometry args={[g.len, ribbonW]} />
      </mesh>
    </group>
  );
}

export function Lanes({ graph, accent, animate, dark = true }: { graph: RouteGraph | null; accent: string; animate: boolean; dark?: boolean }) {
  const lanes = useMemo(() => laneGeometry(graph), [graph]);
  const time = useMemo(() => ({ value: 0 }), []);
  const accentColor = useMemo(() => new THREE.Color(accent), [accent]);
  const passColor = useMemo(() => new THREE.Color(dark ? "#22c55e" : "#15803d"), [dark]);
  useFrame((_, dt) => {
    if (animate) time.value += dt;
  });
  return (
    <group>
      {lanes.map((g) => (
        <LaneRibbon key={g.lane.id} g={g} time={time} dark={dark} color={g.lane.passing_allowed ? passColor : accentColor} opacity={g.lane.passing_allowed ? 0.8 : dark ? 1 : 0.9} />
      ))}
    </group>
  );
}

// --- pads ----------------------------------------------------------------------------------------------------------

const PAD: Record<string, { color: string; label: string }> = {
  station: { color: "#3b82f6", label: "Station" },
  charger: { color: "#f59e0b", label: "Charger" },
  dock: { color: "#a78bfa", label: "Dock" },
};

export function Pads({ graph, dark }: { graph: RouteGraph | null; dark: boolean }) {
  const nodes = (graph?.nodes ?? []).filter((n) => n.type && n.type !== "waypoint");
  return (
    <group>
      {nodes.map((n) => {
        const p = PAD[n.type ?? "station"] ?? PAD.station;
        if (!p) return null;
        return (
          <group key={n.id} position={toScene(n.x, n.y, 0.004)}>
            <mesh rotation={[-Math.PI / 2, 0, 0]}>
              <circleGeometry args={[0.5, 40]} />
              <meshStandardMaterial color={p.color} transparent opacity={dark ? 0.16 : 0.22} emissive={p.color} emissiveIntensity={0.3} />
            </mesh>
            <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.002, 0]}>
              <ringGeometry args={[0.46, 0.52, 48]} />
              <meshBasicMaterial color={p.color} toneMapped={false} />
            </mesh>
            {n.type === "charger" && (
              <mesh position={[0, 0.03, 0]}>
                <boxGeometry args={[0.12, 0.06, 0.4]} />
                <meshStandardMaterial color="#1f2937" emissive={p.color} emissiveIntensity={0.6} />
              </mesh>
            )}
            <TextSprite text={n.id} position={[0, 0.25, 0.75]} color={dark ? "#b4c0d0" : "#334155"} bg={dark ? "rgba(18,18,18,0.85)" : "rgba(255,255,255,0.92)"} />
          </group>
        );
      })}
    </group>
  );
}

// --- lock zones and overtaking ----------------------------------------------------------------------------------------

/** Lock zones: translucent volumes with a label, or (factory style) a quiet painted floor area that turns amber
 * while an AGV holds it. */
export function LockZones({ graph, dark = true, flat = false }: { graph: RouteGraph | null; dark?: boolean; flat?: boolean }) {
  const zones = useMemo(() => {
    const lanes = laneGeometry(graph);
    const byZone = new Map<string, { rect: Rect; lanes: Set<string> }>();
    for (const g of lanes) {
      const z = g.lane.lock_zone_id;
      if (!z) continue;
      const m = g.lane.width_m / 2;
      const r: Rect = [Math.min(g.a.x, g.b.x) - m, Math.min(g.a.y, g.b.y) - m, Math.max(g.a.x, g.b.x) + m, Math.max(g.a.y, g.b.y) + m];
      const cur = byZone.get(z);
      if (!cur) byZone.set(z, { rect: r, lanes: new Set([g.lane.id]) });
      else {
        cur.rect = [Math.min(cur.rect[0], r[0]), Math.min(cur.rect[1], r[1]), Math.max(cur.rect[2], r[2]), Math.max(cur.rect[3], r[3])];
        cur.lanes.add(g.lane.id);
      }
    }
    return [...byZone.entries()];
  }, [graph]);
  const mats = useRef<(THREE.MeshStandardMaterial | null)[]>([]);
  useFrame(() => {
    const agvs = Object.values(useTelemetry.getState().agvs);
    zones.forEach(([, z], i) => {
      const held = agvs.some((a) => a.online && a.status?.current_lane && z.lanes.has(a.status.current_lane));
      const m = mats.current[i];
      if (m) {
        m.color.set(held ? "#f59e0b" : "#7c8cff");
        m.opacity = held ? 0.2 : 0.08;
      }
    });
  });
  return (
    <group>
      {zones.map(([id, z], i) => {
        const [x0, y0, x1, y1] = z.rect;
        return (
          <group key={id}>
            <mesh position={[(x0 + x1) / 2, flat ? 0.007 : 0.6, -(y0 + y1) / 2]}>
              <boxGeometry args={[x1 - x0, flat ? 0.002 : 1.2, y1 - y0]} />
              <meshStandardMaterial
                ref={(m) => {
                  mats.current[i] = m;
                }}
                color="#7c8cff"
                transparent
                opacity={0.08}
                depthWrite={false}
              />
            </mesh>
            {!flat && <TextSprite text={`zone ${id}`} position={[(x0 + x1) / 2, 1.35, -(y0 + y1) / 2]} color={dark ? "#c4b5fd" : "#5b21b6"} bg={dark ? "rgba(18,18,18,0.85)" : "rgba(255,255,255,0.92)"} height={0.022} />}
          </group>
        );
      })}
    </group>
  );
}

/** Passing corridors: a lane that allows passing and carries two or more AGVs glows amber while they share it. */
export function PassingCorridors({ graph, animate }: { graph: RouteGraph | null; animate: boolean }) {
  const lanes = useMemo(() => laneGeometry(graph).filter((g) => g.lane.passing_allowed), [graph]);
  const refs = useRef<(THREE.Mesh | null)[]>([]);
  useFrame((state) => {
    const agvs = Object.values(useTelemetry.getState().agvs);
    lanes.forEach((g, i) => {
      const n = agvs.filter((a) => a.online && a.status?.current_lane === g.lane.id).length;
      const m = refs.current[i];
      if (!m) return;
      m.visible = n >= 2;
      const mat = m.material as THREE.MeshBasicMaterial;
      mat.opacity = 0.16 + (animate ? Math.sin(state.clock.elapsedTime * 4) * 0.06 : 0);
    });
  });
  return (
    <group>
      {lanes.map((g, i) => (
        <mesh
          key={g.lane.id}
          ref={(m) => {
            refs.current[i] = m;
          }}
          visible={false}
          position={toScene(g.mid[0], g.mid[1], 0.01)}
          rotation={[-Math.PI / 2, 0, g.angle]}
        >
          <planeGeometry args={[g.len, g.lane.width_m]} />
          <meshBasicMaterial color="#f59e0b" transparent opacity={0.16} depthWrite={false} toneMapped={false} />
        </mesh>
      ))}
    </group>
  );
}

// --- planned paths --------------------------------------------------------------------------------------------------

export function PathRibbon({ agvId, color }: { agvId: number; color: string }) {
  const path = useTelemetry((s) => (s.agvs[agvId]?.online ? s.paths[agvId] : undefined));
  const pts = useMemo(() => (path?.poses ?? []).map((p) => new THREE.Vector3(p.x ?? 0, 0.03, -(p.y ?? 0))), [path]);
  if (pts.length < 2) return null;
  return (
    <group>
      <Line points={pts} color={color} lineWidth={7} transparent opacity={0.18} depthWrite={false} />
      <Line points={pts} color={color} lineWidth={2.5} transparent opacity={0.95} depthWrite={false} toneMapped={false} />
    </group>
  );
}

// --- LiDAR -----------------------------------------------------------------------------------------------------------

const MAX_POINTS = 2048;

export function LidarField({ agvId, animate }: { agvId: number; animate: boolean }) {
  const geo = useMemo(() => {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(MAX_POINTS * 3), 3));
    g.setAttribute("color", new THREE.BufferAttribute(new Float32Array(MAX_POINTS * 3), 3));
    g.setDrawRange(0, 0);
    return g;
  }, []);
  const angles = useRef<Float32Array>(new Float32Array(MAX_POINTS));
  const last = useRef<unknown>(null);
  const sweep = useRef(0);
  useFrame((_, dt) => {
    const scan = useTelemetry.getState().scans[agvId];
    const pos = geo.getAttribute("position") as THREE.BufferAttribute;
    const col = geo.getAttribute("color") as THREE.BufferAttribute;
    if (scan && scan !== last.current) {
      last.current = scan;
      const pose = { x: scan.pose?.x ?? 0, y: scan.pose?.y ?? 0, theta: scan.pose?.theta ?? 0 };
      const pts = scanPoints(pose, scan.angle_min, scan.angle_increment, scan.ranges_mm).slice(0, MAX_POINTS);
      pts.forEach(([x, y], i) => {
        pos.setXYZ(i, x, 0.2, -y);
        angles.current[i] = Math.atan2(y - pose.y, x - pose.x);
      });
      geo.setDrawRange(0, pts.length);
      pos.needsUpdate = true;
    }
    sweep.current += animate ? dt * 4 : 0;
    const n = geo.drawRange.count;
    for (let i = 0; i < n; i++) {
      const d = animate ? ((((sweep.current - (angles.current[i] ?? 0)) % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI)) / (2 * Math.PI) : 0.3;
      const k = 0.35 + 0.65 * (1 - d);
      col.setXYZ(i, 1 * k, 0.27 * k, 0.27 * k);
    }
    col.needsUpdate = true;
  });
  return (
    <points geometry={geo}>
      <pointsMaterial size={0.07} vertexColors transparent opacity={0.95} depthWrite={false} toneMapped={false} sizeAttenuation />
    </points>
  );
}
