// Live 2D map (PixiJS 8): map image, AGV footprints coloured by status, heading, paths, LiDAR scan of the
// selected AGV. Drawing reads the stores directly on each frame, so telemetry never re-renders React.
// With `replay` it draws a recorded moment instead (Replay screen, P4.2): AGVs and their trails from the getter.
// Lets PixiJS run under the app's strict CSP (no 'unsafe-eval'); the name of the module is misleading.
import "pixi.js/unsafe-eval";

import { Crosshair, Factory, Radar, Route } from "lucide-react";
import { Application, Container, Graphics, Sprite, Text, Texture } from "pixi.js";
import { useEffect, useRef, useState } from "react";

import { useAuth } from "../api/auth";
import type { AgvState, RouteGraph } from "../generated/fleet_api";
import { isStale, useTelemetry } from "../api/telemetry";
import { Button } from "../components/ui/button";
import { apiBase } from "../lib/config";
import { laneAt, type Selection } from "./graphEdit";
import { mergeRects, occupancyFromGray, type Rect } from "./mapData";
import { factoryLayout, type FactoryLayout } from "../three/factory";
import { usePrefs } from "../prefs";
import { cn } from "../lib/utils";
import { TONE_CLASS, statusLook } from "../status";
import { useUi } from "../store";
import type { ReplayAgv } from "../screens/replayLogic";
import {
  AGV_LENGTH_M,
  dragHeading,
  fitBounds,
  footprint,
  hitsAgv,
  nearestWithin,
  panBy,
  scanPoints,
  screenToWorld,
  worldToScreen,
  zoomAt,
  type Bounds,
  type View,
} from "./transform";

const DEFAULT_BOUNDS: Bounds = [0, 0, 30, 20];
const GRID_M = 1;
const ZOOM_STEP = 1.15;
const STALE_ALPHA = 0.45;
const MIN_MARKER_PX = 16;
const NODE_PICK_PX = 12;
const NODE_COLORS: Record<string, number> = { waypoint: 0x8a8a8a, station: 0x3b82f6, charger: 0xf59e0b, dock: 0xa855f7 };
const GOAL_COLOR = 0xf59e0b;

export interface MapPick {
  x: number;
  y: number;
  /** Heading from a drag (press, drag, release), null for a plain click. */
  theta: number | null;
  /** Route-graph node under the pointer, if any. */
  nodeId: string | null;
}

export interface FleetMapProps {
  className?: string;
  /** Show this map instead of the one most AGVs use; null = no map image. */
  map?: { id: string; version?: number } | null;
  /** Read-only route-graph overlay (lanes and nodes). */
  graph?: RouteGraph | null;
  goal?: { x: number; y: number; theta: number | null } | null;
  /** Called for clicks / drags on the map that do not hit an AGV. Setting it turns dragging into picking. */
  onPick?: (pick: MapPick) => void;
  /** Show the Paths / LiDAR / fit toolbar (default true). */
  toolbar?: boolean;
  /** Makes the route-graph overlay editable (Map Studio route editor). */
  editor?: GraphEditorHooks;
  /** Replay: called every frame; the AGVs it returns are drawn (with trails) instead of the live fleet. */
  replay?: () => ReplayAgv[];
}

interface DrawnAgv {
  agv_id: number;
  name: string;
  x: number;
  y: number;
  theta: number;
  state: AgvState | undefined;
  online: boolean;
  stale: boolean;
  map_id: string;
  trail?: [number, number][];
}

export interface GraphEditorHooks {
  selection: Selection;
  /** First node of a lane being drawn: a dashed line follows the pointer until the second node is clicked. */
  laneFrom: string | null;
  /** A node is dragged (done = released). */
  onNodeDrag: (id: string, x: number, y: number, done: boolean) => void;
  /** Click (no drag) on the map: what is under the pointer. */
  onClick: (pick: { x: number; y: number; nodeId: string | null; laneId: string | null }) => void;
  /** Node / lane ids named by validation problems: drawn in red. */
  problems?: ReadonlySet<string>;
  /** Ids named by validation warnings: drawn in amber. */
  warnings?: ReadonlySet<string>;
}
const WARN_COLOR = 0xf59e0b;

const PROBLEM_COLOR = 0xef4444;
const LOCK_COLOR = 0xa78bfa;
const PASSING_COLOR = 0x22c55e;
const GUIDE_COLOR = 0x7c8cff;
/** Alignment guides appear when the selected node is this close (m) to another node's x or y. */
const GUIDE_TOL_M = 0.06;

/** Selection / path / lane colours follow the theme: near-white on black, near-black on white. */
const ink = (dark: boolean) => (dark ? 0xe5e5e5 : 0x18181b);
const TRAIL_COLOR = 0x94a3b8;
const LANE_PICK_PX = 8;

interface MapMeta {
  map_id: string;
  version: number;
  resolution_m: number;
  origin: { x: number; y: number };
  width: number;
  height: number;
  checksum: string;
}

/** Map image styled for the theme: free floor transparent (the glass panel and grid show through), unknown space a
 * faint veil, walls and obstacles in a crisp light (dark theme) or ink (light theme) colour. */
export function styleMapPixels(gray: Uint8ClampedArray, dark: boolean, occupiedThresh = 0.65, freeThresh = 0.196): Uint8ClampedArray {
  const out = new Uint8ClampedArray(gray.length);
  const wall = dark ? [212, 212, 212, 235] : [39, 39, 42, 235];
  const unknown = dark ? [0, 0, 0, 120] : [161, 161, 170, 55];
  for (let i = 0; i < gray.length; i += 4) {
    const p = (255 - (gray[i] ?? 0)) / 255; // ROS map_server occupancy probability
    const c = p >= occupiedThresh ? wall : p <= freeThresh ? null : unknown;
    if (c) {
      out[i] = c[0] ?? 0;
      out[i + 1] = c[1] ?? 0;
      out[i + 2] = c[2] ?? 0;
      out[i + 3] = c[3] ?? 0;
    }
  }
  return out;
}

async function loadMapTexture(mapId: string, version: number | undefined, token: string, dark: boolean): Promise<{ meta: MapMeta; texture: Texture; rects: Rect[] | null } | null> {
  const headers = { Authorization: `Bearer ${token}` };
  const q = version ? `?version=${version}` : "";
  const metaRes = await fetch(`${apiBase()}/api/v1/maps/${encodeURIComponent(mapId)}${q}`, { headers });
  if (!metaRes.ok) return null;
  const meta = (await metaRes.json()) as MapMeta;
  const imgRes = await fetch(`${apiBase()}/api/v1/maps/${encodeURIComponent(mapId)}/image${q}`, { headers });
  if (!imgRes.ok) return null;
  const bitmap = await createImageBitmap(await imgRes.blob());
  const canvas = document.createElement("canvas");
  canvas.width = bitmap.width;
  canvas.height = bitmap.height;
  const ctx = canvas.getContext("2d");
  if (!ctx) return { meta, texture: Texture.from(bitmap), rects: null };
  ctx.drawImage(bitmap, 0, 0);
  const img = ctx.getImageData(0, 0, canvas.width, canvas.height);
  // Occupied cells as rectangles for the "Factory" floor style (walls and racks drawn as a hall).
  const rects = mergeRects(occupancyFromGray(img.data, canvas.width, canvas.height, meta, 2));
  img.data.set(styleMapPixels(img.data, dark));
  ctx.putImageData(img, 0, 0);
  return { meta, texture: Texture.from(canvas), rects };
}

function mapBounds(m: MapMeta): Bounds {
  return [m.origin.x, m.origin.y, m.origin.x + m.width * m.resolution_m, m.origin.y + m.height * m.resolution_m];
}

export function FleetMap({ className, map, graph, goal, onPick, toolbar = true, editor, replay }: FleetMapProps) {
  const host = useRef<HTMLDivElement>(null);
  // Latest props for the per-frame draw loop (updated after render, never during it).
  const propsRef = useRef<{
    map: FleetMapProps["map"];
    graph: RouteGraph | null;
    goal: FleetMapProps["goal"];
    onPick?: (p: MapPick) => void;
    editor?: GraphEditorHooks;
    replay?: () => ReplayAgv[];
    toolbar: boolean;
  }>({ map, graph: graph ?? null, goal, onPick, editor, replay, toolbar });
  useEffect(() => {
    propsRef.current = { map, graph: graph ?? null, goal, onPick, editor, replay, toolbar };
  });
  const pointerWorld = useRef<[number, number] | null>(null);
  const viewRef = useRef<View>({ cx: 15, cy: 10, scale: 20, width: 800, height: 600 });
  const fitRequested = useRef(true);
  const userMoved = useRef(false);
  const boundsRef = useRef<Bounds>(DEFAULT_BOUNDS);
  const { showScan, showPaths, toggleScan, togglePaths } = useUi();
  const floorStyle = usePrefs((s) => s.floorStyle);
  const [synthetic, setSynthetic] = useState(false);
  const setFloorStyle = usePrefs((s) => s.setFloorStyle);

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const app = new Application();
    let destroyed = false;
    let initialized = false;
    let mapSprite: Sprite | null = null;
    let mapMeta: MapMeta | null = null;
    let loadingMap = "";
    const labels = new Map<number, Text>();

    const world = new Container();
    const grid = new Graphics();
    const factoryLayer = new Graphics();
    let mapRects: Rect[] | null = null;
    let layoutCache: { key: unknown[]; layout: FactoryLayout } | null = null;
    const paths = new Graphics();
    const scan = new Graphics();
    const graphLayer = new Graphics();
    const goalLayer = new Graphics();
    const agvLayer = new Graphics();
    const labelLayer = new Container();

    const isDark = () => document.documentElement.classList.contains("dark");

    const draw = () => {
      const v = viewRef.current;
      const tel = useTelemetry.getState();
      const ui = useUi.getState();
      const now = Date.now();
      if (fitRequested.current) {
        viewRef.current = fitBounds(v, boundsRef.current);
        fitRequested.current = false;
      }
      const view = viewRef.current;
      const [x0, y0] = worldToScreen(view, 0, 0);
      const replayAgvs = propsRef.current.replay?.() ?? null;
      const drawn: DrawnAgv[] = replayAgvs
        ? replayAgvs.map((a) => ({ ...a, online: true, stale: false }))
        : Object.values(tel.agvs).flatMap((agv) => {
            const st = agv.status;
            if (!st?.pose) return [];
            const { x = 0, y = 0, theta = 0 } = st.pose;
            return [{ agv_id: agv.agv_id, name: agv.name, x, y, theta, state: st.state, online: agv.online, stale: isStale(agv, tel.config, now), map_id: st.map_id ?? "" }];
          });
      const dark = isDark();
      const SELECT_COLOR = ink(dark);
      const gridColor = dark ? 0x1f1f1f : 0xe4e4e7;

      // "Factory" floor style (fleet and cockpit views; Map Studio keeps the schematic map for editing).
      // A synthetic plant needs something to build around (the route graph or the occupancy map): without either it
      // would place machines where AGVs drive, so the plain map is shown instead.
      const factory =
        usePrefs.getState().floorStyle === "factory" && propsRef.current.map === undefined && !propsRef.current.editor && (propsRef.current.graph != null || (mapRects?.length ?? 0) > 0);
      factoryLayer.clear();
      if (factory) {
        const graphNow = propsRef.current.graph;
        const ext: Rect | null = mapMeta ? mapBounds(mapMeta) : null;
        if (!layoutCache || layoutCache.key[0] !== mapRects || layoutCache.key[1] !== graphNow) {
          const pts = drawn.map((a) => [a.x, a.y] as [number, number]);
          layoutCache = { key: [mapRects, graphNow], layout: factoryLayout(mapRects, ext, graphNow, pts) };
          if (!mapMeta) {
            boundsRef.current = layoutCache.layout.extent;
            if (!userMoved.current) fitRequested.current = true;
          }
        }
        const L = layoutCache.layout;
        setSynthetic(L.synthetic);
        const rectPx = ([rx0, ry0, rx1, ry1]: Rect) => {
          const [sx0, sy0] = worldToScreen(view, rx0, ry1);
          const [sx1, sy1] = worldToScreen(view, rx1, ry0);
          return [sx0, sy0, Math.max(1, sx1 - sx0), Math.max(1, sy1 - sy0)] as const;
        };
        // concrete slab + 5 m expansion joints
        factoryLayer.rect(...rectPx(L.extent)).fill({ color: dark ? 0x2e2e2c : 0xd3d1cb });
        const [fx0, fy0, fx1, fy1] = L.extent;
        for (let jx = Math.ceil(fx0 / 5) * 5; jx <= fx1; jx += 5) {
          const [a1, b1] = worldToScreen(view, jx, fy0);
          const [, b2] = worldToScreen(view, jx, fy1);
          factoryLayer.moveTo(a1, b1).lineTo(a1, b2);
        }
        for (let jy = Math.ceil(fy0 / 5) * 5; jy <= fy1; jy += 5) {
          const [a1, b1] = worldToScreen(view, fx0, jy);
          const [a2] = worldToScreen(view, fx1, jy);
          factoryLayer.moveTo(a1, b1).lineTo(a2, b1);
        }
        factoryLayer.stroke({ width: 1, color: dark ? 0x1f1f1e : 0xa8a6a0, alpha: 0.7 });
        // zones: epoxy production floors with yellow borders, storage bays with white lines
        for (const z of L.zones) {
          const [zx, zy, zw, zh] = rectPx(z.rect);
          if (z.kind === "production") factoryLayer.rect(zx, zy, zw, zh).fill({ color: dark ? 0x4d5a63 : 0x9fb0ba }).stroke({ width: Math.max(1, view.scale * 0.1), color: 0xf2c230 });
          else factoryLayer.rect(zx, zy, zw, zh).stroke({ width: Math.max(1, view.scale * 0.05), color: 0xf2f2f0, alpha: 0.8 });
        }
        // pedestrian walkway (green, white edges) and zebra crossings
        for (const w of L.walkways) factoryLayer.rect(...rectPx(w)).fill({ color: 0x2f8a4f }).stroke({ width: 1, color: 0xf2f2f0, alpha: 0.9 });
        for (const c of L.crossings) {
          const [x0c, y0c, x1c, y1c] = c.rect;
          if (c.vertical) for (let x = x0c + 0.15; x + 0.3 <= x1c; x += 0.6) factoryLayer.rect(...rectPx([x, y0c, x + 0.3, y1c])).fill({ color: 0xf2f2f0 });
          else for (let y = y0c + 0.15; y + 0.3 <= y1c; y += 0.6) factoryLayer.rect(...rectPx([x0c, y, x1c, y + 0.3])).fill({ color: 0xf2f2f0 });
        }
        // loading docks: hatched apron, roller door in the wall
        for (const d of L.docks) {
          const [ax2, ay2, aw, ah] = rectPx(d.apron);
          factoryLayer.rect(ax2, ay2, aw, ah).stroke({ width: Math.max(1.5, view.scale * 0.1), color: 0xf2c230 });
          for (let i = -ah; i < aw; i += Math.max(6, view.scale * 0.6)) {
            const sx = Math.max(0, i);
            const ex = Math.min(aw, i + ah);
            if (ex > sx) factoryLayer.moveTo(ax2 + sx, ay2 + ah - (sx - i)).lineTo(ax2 + ex, ay2 + ah - (ex - i));
          }
          factoryLayer.stroke({ width: Math.max(1, view.scale * 0.08), color: 0xf2c230, alpha: 0.85 });
          factoryLayer.rect(...rectPx(d.door)).fill({ color: 0xa9afb6 });
        }
        // office: glass walls, desks
        if (L.office) {
          const [ox, oy, ow, oh] = rectPx(L.office);
          factoryLayer.rect(ox, oy, ow, oh).fill({ color: dark ? 0x6b6f74 : 0xd6d8db }).stroke({ width: Math.max(2, view.scale * 0.1), color: 0x7fb0c8 });
          const [o0, o1, o2] = L.office;
          for (let i = 0; i < 3; i++) {
            const dx = o0 + 1 + i * ((o2 - o0 - 2) / 3);
            factoryLayer.rect(...rectPx([dx, o1 + 1, dx + 1.6, o1 + 1.8])).fill({ color: 0xe7e2d8 }).stroke({ width: 1, color: 0x6b7078 });
          }
        }
        // machines (top views)
        for (const m of L.machines) {
          const [mx0, my0, mx1, my1] = m.rect;
          const cxm = (mx0 + mx1) / 2;
          const cym = (my0 + my1) / 2;
          if (m.kind === "cnc") {
            const bw = Math.min(3.4, mx1 - mx0 - 1.6);
            const bd = Math.min(2.2, my1 - my0 - 1.2);
            factoryLayer.rect(...rectPx([cxm - bw / 2 - 0.4, cym - bd / 2, cxm + bw / 2 - 0.4, cym + bd / 2])).fill({ color: 0xe3e6e9 }).stroke({ width: Math.max(1, view.scale * 0.08), color: 0x3b6ea8 });
            factoryLayer.rect(...rectPx([cxm + bw / 2 - 0.25, cym - 0.35, cxm + bw / 2 + 0.45, cym + 0.35])).fill({ color: 0x2e3238 });
          } else if (m.kind === "assembly") {
            factoryLayer.rect(...rectPx([mx0 + 0.5, my0 + 0.5, mx1 - 0.5, my0 + 1.4])).rect(...rectPx([mx0 + 0.5, my1 - 1.4, mx1 - 0.5, my1 - 0.5])).fill({ color: 0xc9a36d }).stroke({ width: 1, color: 0x4b5563 });
          } else if (m.kind === "robot") {
            factoryLayer.rect(...rectPx([mx0 + 0.3, my0 + 0.3, mx1 - 0.3, my1 - 0.3])).stroke({ width: Math.max(1.5, view.scale * 0.08), color: 0xf2c230 });
            const [rx2, ry2] = worldToScreen(view, cxm, cym);
            factoryLayer.circle(rx2, ry2, Math.max(3, view.scale * 0.45)).fill({ color: 0xf97316 });
            factoryLayer.moveTo(rx2, ry2).lineTo(rx2 + view.scale * 1.0, ry2 - view.scale * 0.3).stroke({ width: Math.max(2, view.scale * 0.2), color: 0xf97316 });
          } else {
            factoryLayer.rect(...rectPx(m.rect)).fill({ color: 0x1f2328 }).stroke({ width: Math.max(1, view.scale * 0.08), color: 0x9aa1a9 });
            const along = mx1 - mx0 >= my1 - my0;
            for (let t = 0.5; t < (along ? mx1 - mx0 : my1 - my0); t += 1.3) factoryLayer.rect(...rectPx(along ? [mx0 + t, cym - 0.22, mx0 + t + 0.5, cym + 0.22] : [cxm - 0.22, my0 + t, cxm + 0.22, my0 + t + 0.5])).fill({ color: 0xb88a55 });
          }
        }
        // floor pallet stacks
        for (const pr of L.pallets) factoryLayer.rect(...rectPx(pr)).fill({ color: 0xb88a55 }).stroke({ width: 1, color: 0xa07a4f });
        // racks: orange beam frame, blue uprights at the ends, cartons inside
        for (const r of L.racks) {
          const [rx, ry, rw, rh] = rectPx(r);
          factoryLayer.rect(rx, ry, rw, rh).fill({ color: 0xb88a55 }).stroke({ width: Math.max(1, view.scale * 0.06), color: 0xe8731a });
          const u = Math.max(2, view.scale * 0.1);
          factoryLayer.rect(rx, ry, u, rh).rect(rx + rw - u, ry, u, rh).fill({ color: 0x1f4e8c });
        }
        for (const w of L.walls) factoryLayer.rect(...rectPx(w)).fill({ color: dark ? 0x6b6b6e : 0x3f3f42 });
        for (const [cx2, cy2] of L.columns) {
          const [sx, sy] = worldToScreen(view, cx2, cy2);
          const c = Math.max(3, view.scale * 0.35);
          factoryLayer.rect(sx - c / 2, sy - c / 2, c, c).fill({ color: 0xf2c230 }).stroke({ width: 1, color: 0x2a2a2a });
        }
      }
      grid.visible = !factory;
      if (!factory) setSynthetic(false);

      // Map image
      if (mapSprite) mapSprite.visible = !factory;
      if (mapSprite && mapMeta) {
        const [left, top] = worldToScreen(view, mapMeta.origin.x, mapMeta.origin.y + mapMeta.height * mapMeta.resolution_m);
        mapSprite.position.set(left, top);
        mapSprite.width = mapMeta.width * mapMeta.resolution_m * view.scale;
        mapSprite.height = mapMeta.height * mapMeta.resolution_m * view.scale;
        mapSprite.alpha = 1;
      }

      // Grid (1 m) when zoomed in enough
      grid.clear();
      if (view.scale * GRID_M >= 8) {
        const [wx0, wy1] = screenToWorld(view, 0, 0);
        const [wx1, wy0] = screenToWorld(view, view.width, view.height);
        for (let gx = Math.floor(wx0); gx <= wx1; gx += GRID_M) {
          const [sx] = worldToScreen(view, gx, 0);
          grid.moveTo(sx, 0).lineTo(sx, view.height);
        }
        for (let gy = Math.floor(wy0); gy <= wy1; gy += GRID_M) {
          const [, sy] = worldToScreen(view, 0, gy);
          grid.moveTo(0, sy).lineTo(view.width, sy);
        }
        grid.stroke({ width: 1, color: gridColor, alpha: 0.6 });
      }
      grid.circle(x0, y0, 3).fill({ color: gridColor });

      // Paths
      paths.clear();
      if (replayAgvs) {
        for (const a of replayAgvs) {
          a.trail.forEach(([tx, ty], i) => {
            const [sx, sy] = worldToScreen(view, tx, ty);
            if (i === 0) paths.moveTo(sx, sy);
            else paths.lineTo(sx, sy);
          });
          if (a.trail.length > 1) paths.stroke({ width: 2, color: TRAIL_COLOR, alpha: 0.7 });
        }
      } else if (ui.showPaths) {
        for (const [id, p] of Object.entries(tel.paths)) {
          const pts = p.poses ?? [];
          if (pts.length < 2 || !tel.agvs[Number(id)]?.online) continue;
          pts.forEach((q, i) => {
            const [sx, sy] = worldToScreen(view, q.x ?? 0, q.y ?? 0);
            if (i === 0) paths.moveTo(sx, sy);
            else paths.lineTo(sx, sy);
          });
          paths.stroke({ width: 2.5, color: ink(dark), alpha: dark ? 0.7 : 0.8 });
        }
      }

      // Route-graph overlay (read-only)
      graphLayer.clear();
      const g = propsRef.current.graph;
      if (g) {
        const gNodes = g.nodes ?? [];
        const nodes = new Map(gNodes.map((n) => [n.id, n]));
        for (const lane of g.lanes ?? []) {
          const a = nodes.get(lane.from);
          const b = nodes.get(lane.to);
          if (!a || !b) continue;
          const [ax, ay] = worldToScreen(view, a.x, a.y);
          const [bx, by] = worldToScreen(view, b.x, b.y);
          const edNow = propsRef.current.editor;
          const bad = edNow?.problems?.has(lane.id) ?? false;
          const warn = !bad && (edNow?.warnings?.has(lane.id) ?? false);
          if (edNow) {
            // Editor: the lane band drawn to scale (true width), lock zones tinted, passing lanes with green edges.
            const bandPx = Math.max(2, lane.width_m * view.scale);
            const bandColor = bad ? PROBLEM_COLOR : warn ? WARN_COLOR : lane.lock_zone_id ? LOCK_COLOR : lane.passing_allowed ? PASSING_COLOR : ink(dark);
            graphLayer.moveTo(ax, ay).lineTo(bx, by).stroke({ width: bandPx, color: bandColor, alpha: lane.lock_zone_id ? 0.22 : 0.12, cap: "round" });
            if (lane.passing_allowed && bandPx > 8) {
              const nx = -(by - ay);
              const ny = bx - ax;
              const nl = Math.hypot(nx, ny) || 1;
              const ox = (nx / nl) * (bandPx / 2);
              const oy = (ny / nl) * (bandPx / 2);
              graphLayer.moveTo(ax + ox, ay + oy).lineTo(bx + ox, by + oy).moveTo(ax - ox, ay - oy).lineTo(bx - ox, by - oy).stroke({ width: 1.5, color: PASSING_COLOR, alpha: 0.7 });
            }
            graphLayer.moveTo(ax, ay).lineTo(bx, by).stroke({ width: bad ? 3 : 2, color: bad ? PROBLEM_COLOR : warn ? WARN_COLOR : ink(dark), alpha: 0.85 });
          } else if (usePrefs.getState().floorStyle === "factory" && propsRef.current.map === undefined) {
            // painted floor markings: yellow lane edges, white centre line
            const half = (lane.width_m / 2) * view.scale;
            const nx = -(by - ay);
            const ny = bx - ax;
            const nl = Math.hypot(nx, ny) || 1;
            const ox = (nx / nl) * half;
            const oy = (ny / nl) * half;
            const lw = Math.max(1.5, view.scale * 0.09);
            graphLayer.moveTo(ax + ox, ay + oy).lineTo(bx + ox, by + oy).moveTo(ax - ox, ay - oy).lineTo(bx - ox, by - oy).stroke({ width: lw, color: 0xf2c230, alpha: 0.95 });
            graphLayer.moveTo(ax, ay).lineTo(bx, by).stroke({ width: Math.max(1, lw * 0.7), color: 0xf2f2f0, alpha: lane.direction === "one_way" ? 0.0 : 0.6 });
          } else {
            const widthPx = Math.max(2, Math.min(lane.width_m * view.scale * 0.25, 10));
            graphLayer.moveTo(ax, ay).lineTo(bx, by).stroke({ width: widthPx, color: lane.passing_allowed ? (dark ? 0x22c55e : 0x15803d) : dark ? 0x8a8a8a : 0x52525b, alpha: dark ? 0.4 : 0.5 });
          }
          if (lane.direction === "one_way") {
            const mx = (ax + bx) / 2;
            const my = (ay + by) / 2;
            const ang = Math.atan2(by - ay, bx - ax);
            const s = 7;
            graphLayer
              .poly([mx + Math.cos(ang) * s, my + Math.sin(ang) * s, mx + Math.cos(ang + 2.5) * s, my + Math.sin(ang + 2.5) * s, mx + Math.cos(ang - 2.5) * s, my + Math.sin(ang - 2.5) * s])
              .fill({ color: ink(dark), alpha: 0.85 });
          }
        }
        const ed = propsRef.current.editor;
        for (const n of gNodes) {
          const [sx, sy] = worldToScreen(view, n.x, n.y);
          const r = n.type === "waypoint" ? (ed ? 5 : 3) : ed ? 8 : 6;
          const badNode = ed?.problems?.has(n.id) ?? false;
          const warnNode = !badNode && (ed?.warnings?.has(n.id) ?? false);
          if (badNode || warnNode) graphLayer.circle(sx, sy, r + 6).stroke({ width: 2.5, color: badNode ? PROBLEM_COLOR : WARN_COLOR, alpha: 0.9 });
          graphLayer.circle(sx, sy, r).fill({ color: NODE_COLORS[n.type ?? "waypoint"] ?? 0x8b95a5 }).stroke({ width: 1, color: 0x000000, alpha: 0.6 });
          if (ed && n.heading != null) {
            graphLayer
              .moveTo(sx, sy)
              .lineTo(sx + Math.cos(n.heading) * (r + 8), sy - Math.sin(n.heading) * (r + 8))
              .stroke({ width: 2, color: ink(dark), alpha: 0.9 });
          }
        }
        if (ed) {
          const sel = ed.selection;
          const ringId = sel?.kind === "node" ? sel.id : ed.laneFrom;
          const ring = ringId ? nodes.get(ringId) : undefined;
          if (ring) {
            const [sx, sy] = worldToScreen(view, ring.x, ring.y);
            graphLayer.circle(sx, sy, 12).stroke({ width: 2.5, color: SELECT_COLOR });
            // Snapping guides: dashed lines to every node aligned with the selected one.
            for (const o of gNodes) {
              if (o.id === ring.id) continue;
              const [ox, oy] = worldToScreen(view, o.x, o.y);
              const dashed = (x0: number, y0: number, x1: number, y1: number) => {
                const len = Math.hypot(x1 - x0, y1 - y0);
                for (let t = 0; t < len; t += 10) {
                  const t2 = Math.min(len, t + 5);
                  graphLayer.moveTo(x0 + ((x1 - x0) * t) / len, y0 + ((y1 - y0) * t) / len).lineTo(x0 + ((x1 - x0) * t2) / len, y0 + ((y1 - y0) * t2) / len);
                }
              };
              if (Math.abs(o.x - ring.x) < GUIDE_TOL_M) dashed(sx, sy, ox, oy);
              if (Math.abs(o.y - ring.y) < GUIDE_TOL_M) dashed(sx, sy, ox, oy);
            }
            graphLayer.stroke({ width: 1.2, color: GUIDE_COLOR, alpha: 0.85 });
          }
          if (sel?.kind === "lane") {
            const lane = (g.lanes ?? []).find((l) => l.id === sel.id);
            const a = lane && nodes.get(lane.from);
            const b = lane && nodes.get(lane.to);
            if (a && b) {
              const [ax, ay] = worldToScreen(view, a.x, a.y);
              const [bx, by] = worldToScreen(view, b.x, b.y);
              graphLayer.moveTo(ax, ay).lineTo(bx, by).stroke({ width: 3, color: SELECT_COLOR, alpha: 0.9 });
            }
          }
          const from = ed.laneFrom ? nodes.get(ed.laneFrom) : undefined;
          const pw = pointerWorld.current;
          if (from && pw) {
            const [ax, ay] = worldToScreen(view, from.x, from.y);
            const [bx, by] = worldToScreen(view, pw[0], pw[1]);
            const len = Math.hypot(bx - ax, by - ay);
            for (let t = 0; t < len; t += 12) {
              const t2 = Math.min(len, t + 6);
              graphLayer
                .moveTo(ax + ((bx - ax) * t) / len, ay + ((by - ay) * t) / len)
                .lineTo(ax + ((bx - ax) * t2) / len, ay + ((by - ay) * t2) / len);
            }
            graphLayer.stroke({ width: 2, color: SELECT_COLOR, alpha: 0.9 });
          }
        }
      }

      // Navigation goal marker
      goalLayer.clear();
      const goalNow = propsRef.current.goal;
      if (goalNow) {
        const [gx, gy] = worldToScreen(view, goalNow.x, goalNow.y);
        goalLayer.circle(gx, gy, 9).stroke({ width: 2.5, color: GOAL_COLOR });
        goalLayer.moveTo(gx - 13, gy).lineTo(gx + 13, gy).moveTo(gx, gy - 13).lineTo(gx, gy + 13).stroke({ width: 1.5, color: GOAL_COLOR });
        if (goalNow.theta != null) {
          goalLayer.moveTo(gx, gy).lineTo(gx + Math.cos(goalNow.theta) * 28, gy - Math.sin(goalNow.theta) * 28).stroke({ width: 3, color: GOAL_COLOR });
        }
      }

      // LiDAR scan of the selected AGV
      scan.clear();
      const sel = ui.selected;
      const sc = sel != null ? tel.scans[sel] : undefined;
      if (!replayAgvs && ui.showScan && sc && sel != null && !isStale(tel.agvs[sel], tel.config, now)) {
        const pose = { x: sc.pose?.x ?? 0, y: sc.pose?.y ?? 0, theta: sc.pose?.theta ?? 0 };
        for (const [wx, wy] of scanPoints(pose, sc.angle_min, sc.angle_increment, sc.ranges_mm)) {
          const [sx, sy] = worldToScreen(view, wx, wy);
          scan.rect(sx - 1, sy - 1, 2, 2);
        }
        scan.fill({ color: 0xef4444, alpha: 0.85 });
      }

      // AGVs
      agvLayer.clear();
      const seen = new Set<number>();
      for (const agv of drawn) {
        seen.add(agv.agv_id);
        const { stale, x, y, theta } = agv;
        const look = statusLook(agv.state, agv.online, stale);
        const color = TONE_CLASS[look.tone].hex;
        const alpha = stale ? STALE_ALPHA : 0.9;
        const [cx, cy] = worldToScreen(view, x, y);
        const isSel = agv.agv_id === sel;
        // State glow ring (pulsing red for E-stop / fault, accent for the selection).
        const pulse = 0.5 + 0.5 * Math.sin(now / 260);
        const ringR = Math.max(AGV_LENGTH_M * view.scale * 0.85, MIN_MARKER_PX);
        if (look.tone === "fault") {
          agvLayer.circle(cx, cy, ringR + 4 + pulse * 4).fill({ color: 0xef4444, alpha: 0.12 + 0.12 * pulse });
          agvLayer.circle(cx, cy, ringR + 2).stroke({ width: 2, color: 0xef4444, alpha: 0.5 + 0.4 * pulse });
        } else if (!stale) {
          agvLayer.circle(cx, cy, ringR).fill({ color, alpha: 0.10 });
        }
        if (isSel) agvLayer.circle(cx, cy, ringR + 6).stroke({ width: 2, color: SELECT_COLOR, alpha: 0.9 });
        // Real footprint when zoomed in; a fixed-size marker when the AGV would be too small to see.
        const footprintPx = AGV_LENGTH_M * view.scale;
        if (footprintPx >= MIN_MARKER_PX) {
          const corners = footprint(x, y, theta).flatMap(([wx, wy]) => worldToScreen(view, wx, wy));
          agvLayer.poly(corners).fill({ color, alpha }).stroke({ width: isSel ? 3 : 1.5, color: isSel ? 0xffffff : 0x000000, alpha: 0.8 });
        } else {
          agvLayer.circle(cx, cy, MIN_MARKER_PX / 2).fill({ color, alpha }).stroke({ width: isSel ? 3 : 1.5, color: isSel ? 0xffffff : 0x000000, alpha: 0.8 });
        }
        // heading arrow
        const arrowPx = Math.max(footprintPx * 0.7, MIN_MARKER_PX * 0.8);
        const hx = cx + Math.cos(theta) * arrowPx;
        const hy = cy - Math.sin(theta) * arrowPx;
        agvLayer.moveTo(cx, cy).lineTo(hx, hy).stroke({ width: 2.5, color: 0xffffff, alpha });
        let label = labels.get(agv.agv_id);
        if (!label) {
          label = new Text({ text: agv.name, style: { fontSize: 12, fill: 0xffffff, fontFamily: "Geist Variable, Segoe UI", fontWeight: "600", stroke: { color: 0x000000, width: 3 } } });
          label.label = "";
          label.anchor.set(0.5, 1.6);
          labels.set(agv.agv_id, label);
          labelLayer.addChild(label);
        }
        label.text = agv.name;
        // Label colours follow the theme: light text with a dark halo on black, dark text with a white halo on white.
        const themeKey = dark ? "d" : "l";
        if (label.label !== themeKey) {
          label.label = themeKey;
          label.style.fill = dark ? 0xf5f5f5 : 0x18181b;
          label.style.stroke = { color: dark ? 0x000000 : 0xffffff, width: dark ? 3 : 4 };
        }
        label.position.set(cx, cy);
        label.alpha = stale ? 0.6 : 1;
        // The cockpit mini-map (no toolbar) is too small for names: markers only.
        label.visible = propsRef.current.toolbar;
      }
      for (const [id, label] of labels) {
        if (!seen.has(id)) {
          label.destroy();
          labels.delete(id);
        }
      }

      // Map image: the explicit `map` prop, else the map most AGVs are on (loaded once per id/version).
      const explicit = propsRef.current.map;
      let wantedId: string;
      let wantedVersion: number | undefined;
      if (explicit !== undefined) {
        wantedId = explicit?.id ?? "";
        wantedVersion = explicit?.version;
      } else {
        const counts = new Map<string, number>();
        for (const a of drawn) {
          if (a.map_id) counts.set(a.map_id, (counts.get(a.map_id) ?? 0) + 1);
        }
        wantedId = [...counts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? "";
      }
      const wantedKey = wantedId ? `${wantedId}@${wantedVersion ?? "latest"}@${isDark() ? "d" : "l"}` : "";
      const token = useAuth.getState().token;
      if (wantedKey !== loadingMap && token) {
        loadingMap = wantedKey;
        if (!wantedId) {
          mapSprite?.destroy();
          mapSprite = null;
          mapMeta = null;
          return;
        }
        void loadMapTexture(wantedId, wantedVersion, token, isDark()).then((res) => {
          if (destroyed || loadingMap !== wantedKey) return;
          mapSprite?.destroy();
          mapSprite = null;
          mapMeta = null;
          if (res) {
            mapMeta = res.meta;
            mapRects = res.rects;
            mapSprite = new Sprite(res.texture);
            world.addChildAt(mapSprite, 0);
            boundsRef.current = mapBounds(res.meta);
            fitRequested.current = true;
          }
        });
      }
    };

    let dragging: {
      x: number;
      y: number;
      moved: boolean;
      startX: number;
      startY: number;
      picking: boolean;
      node: string | null; // route editor: node being dragged
    } | null = null;
    const toWorld = (e: PointerEvent): [number, number] => {
      const rect = el.getBoundingClientRect();
      return screenToWorld(viewRef.current, e.clientX - rect.left, e.clientY - rect.top);
    };
    const agvAt = (wx: number, wy: number) =>
      Object.values(useTelemetry.getState().agvs).find((a) => {
        const p = a.status?.pose;
        return p && hitsAgv(wx, wy, p.x ?? 0, p.y ?? 0, p.theta ?? 0);
      });
    const nodeAt = (wx: number, wy: number) =>
      nearestWithin(propsRef.current.graph?.nodes ?? [], wx, wy, NODE_PICK_PX / viewRef.current.scale);
    const onDown = (e: PointerEvent) => {
      // With onPick, a left-button drag that does not start on an AGV sets a goal heading instead of panning.
      // In the route editor a drag that starts on a node moves the node; shift-drag always pans.
      const [wx, wy] = toWorld(e);
      const editing = !!propsRef.current.editor && e.button === 0 && !e.shiftKey;
      const node = editing ? (nodeAt(wx, wy)?.id ?? null) : null;
      const picking = !editing && !!propsRef.current.onPick && e.button === 0 && !e.shiftKey && !agvAt(wx, wy);
      dragging = { x: e.clientX, y: e.clientY, moved: false, startX: e.clientX, startY: e.clientY, picking, node };
      (e.target as Element).setPointerCapture(e.pointerId);
    };
    const onMove = (e: PointerEvent) => {
      if (propsRef.current.editor) pointerWorld.current = toWorld(e);
      if (!dragging) return;
      const dx = e.clientX - dragging.x;
      const dy = e.clientY - dragging.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) dragging.moved = true;
      if (dragging.node) {
        if (dragging.moved) {
          const [wx, wy] = toWorld(e);
          propsRef.current.editor?.onNodeDrag(dragging.node, wx, wy, false);
        }
      } else if (!dragging.picking) {
        if (dragging.moved) userMoved.current = true;
        viewRef.current = panBy(viewRef.current, dx, dy);
      }
      dragging.x = e.clientX;
      dragging.y = e.clientY;
    };
    const onUp = (e: PointerEvent) => {
      const d = dragging;
      dragging = null;
      if (!d) return;
      const rect = el.getBoundingClientRect();
      const [wx, wy] = toWorld(e);
      const ed = propsRef.current.editor;
      if (ed && d.node && d.moved) {
        ed.onNodeDrag(d.node, wx, wy, true);
        return;
      }
      if (ed && !d.moved && e.button === 0) {
        const g = propsRef.current.graph;
        const node = nodeAt(wx, wy);
        const lane = !node && g ? laneAt(g, wx, wy, LANE_PICK_PX / viewRef.current.scale) : null;
        ed.onClick({ x: wx, y: wy, nodeId: node?.id ?? null, laneId: lane?.id ?? null });
        return;
      }
      if (ed) return;
      const onPickNow = propsRef.current.onPick;
      if (d.picking && onPickNow) {
        const [sx, sy] = screenToWorld(viewRef.current, d.startX - rect.left, d.startY - rect.top);
        const nodes = propsRef.current.graph?.nodes ?? [];
        const node = nearestWithin(nodes, sx, sy, NODE_PICK_PX / viewRef.current.scale);
        onPickNow({ x: node?.x ?? sx, y: node?.y ?? sy, theta: dragHeading(sx, sy, wx, wy), nodeId: node?.id ?? null });
        return;
      }
      if (d.moved) return;
      const hit = agvAt(wx, wy);
      if (hit || !onPickNow) useUi.getState().select(hit ? hit.agv_id : null);
    };
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      userMoved.current = true;
      const rect = el.getBoundingClientRect();
      viewRef.current = zoomAt(viewRef.current, e.clientX - rect.left, e.clientY - rect.top, e.deltaY < 0 ? ZOOM_STEP : 1 / ZOOM_STEP);
    };

    void app.init({ resizeTo: el, backgroundAlpha: 0, antialias: true, autoDensity: true, resolution: window.devicePixelRatio || 1 }).then(() => {
      if (destroyed) {
        app.destroy(true);
        return;
      }
      initialized = true;
      el.appendChild(app.canvas);
      world.addChild(factoryLayer, grid, graphLayer, paths, scan, goalLayer, agvLayer, labelLayer);
      app.stage.addChild(world);
      app.canvas.addEventListener("pointerdown", onDown);
      app.canvas.addEventListener("pointermove", onMove);
      app.canvas.addEventListener("pointerup", onUp);
      app.canvas.addEventListener("wheel", onWheel, { passive: false });
      app.ticker.add(() => {
        const { width, height } = app.screen;
        const resized = width !== viewRef.current.width || height !== viewRef.current.height;
        viewRef.current = { ...viewRef.current, width, height };
        // Keep the whole floor in view as the window changes size, until the user pans or zooms.
        if (resized && !userMoved.current) fitRequested.current = true;
        draw();
      });
    });

    return () => {
      destroyed = true;
      if (initialized) app.destroy(true, { children: true });
    };
  }, []);

  return (
    <div className={cn("glass-1 @container relative overflow-hidden rounded-xl", className)}>
      <div ref={host} className="absolute inset-0" aria-label="Live fleet map" role="img" />
      {synthetic && toolbar && (
        <div className="absolute bottom-3 left-3 rounded-md border border-border bg-panel-3/90 px-2.5 py-1 text-xs text-muted">
          No floor map yet: synthetic factory layout around the route graph
        </div>
      )}
      {toolbar && (
      <div className="absolute right-2 top-2 flex gap-1">
        {map === undefined && (
          <Button size="sm" variant="toggle" onClick={() => setFloorStyle(floorStyle === "factory" ? "schematic" : "factory")} aria-pressed={floorStyle === "factory"} title="Realistic factory floor (synthetic when there is no floor map) or the schematic map">
            <Factory className="h-4 w-4" aria-hidden /> <span className="@max-[780px]:sr-only">Factory</span>
          </Button>
        )}
        <Button size="sm" variant="toggle" onClick={togglePaths} aria-pressed={showPaths}>
          <Route className="h-4 w-4" aria-hidden /> <span className="@max-[780px]:sr-only">Paths</span>
        </Button>
        <Button size="sm" variant="toggle" onClick={toggleScan} aria-pressed={showScan} title="LiDAR scan of the selected AGV">
          <Radar className="h-4 w-4" aria-hidden /> <span className="@max-[780px]:sr-only">LiDAR</span>
        </Button>
        <Button
          size="sm"
          onClick={() => {
            userMoved.current = false;
            fitRequested.current = true;
          }}
          aria-label="Fit map to view"
        >
          <Crosshair className="h-4 w-4" aria-hidden />
        </Button>
      </div>
      )}
    </div>
  );
}
