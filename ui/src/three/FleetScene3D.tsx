// Fleet digital twin (UI.6): the immersive view on the Fleet Overview. Floor and walls from the occupancy map,
// lanes as glowing guide lines with flowing chevrons, labelled pads, lock-zone volumes, AGVs (procedural model,
// smooth interpolation between 10 Hz updates, state ring, path ribbon, floating label), optional LiDAR field,
// passing corridors. Click an AGV to fly to it, double-click to follow; orbit / pan / zoom with limits.
// Loaded lazily (three.js stays out of the start-up bundle). Quality presets drop shadows / postprocessing.
import { CameraControls, ContactShadows, Grid, Html, Sparkles } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { Bloom, EffectComposer, Vignette } from "@react-three/postprocessing";
import { Crosshair, Factory, LocateFixed, Radar, Route, Video } from "lucide-react";
import { memo, useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";

import { useRouteGraphForMap } from "../api/queries";
import { isStale, useTelemetry } from "../api/telemetry";
import { Button } from "../components/ui/button";
import { currentAccent, STATUS_HEX } from "../design-system/tokens";
import type { RouteGraph } from "../generated/fleet_api";
import { cn } from "../lib/utils";
import { useMappingAgv } from "../map/liveMap";
import { mapExtent, mergeRects, type OccGrid, type Rect } from "../map/mapData";
import { motionReduced, usePrefs, type FloorStyle } from "../prefs";
import { statusLook, type Tone } from "../status";
import { useUi } from "../store";
import { AgvModel } from "./AgvModel";
import { useQualitySettings, type QualitySettings } from "./quality";
import { StaticEnvironment } from "./StaticEnvironment";
import { factoryLayout } from "./factory";
import { FactoryFloor } from "./FactoryScene";
import { LidarField, Lanes, LockZones, MapFloor, Pads, PassingCorridors, PathRibbon, ScannedFloor, Trail, Walls } from "./SceneParts";
import { useSceneMap } from "./useSceneMap";

const MIN_DIST = 2.5;
const MAX_DIST = 70;
const FLY_OFFSET: [number, number, number] = [3.2, 3.4, 3.6];
/** Position smoothing (1/s): high enough to track, low enough to hide 10 Hz steps. */
const SMOOTH = 9;

interface ActorInfo {
  id: number;
  name: string;
  tone: Tone;
}

function useActors(): ActorInfo[] {
  // String key: re-render the scene graph only when the roster or a state colour changes.
  const key = useTelemetry((s) => {
    const now = Date.now();
    return Object.values(s.agvs)
      .filter((a) => a.status?.pose)
      .sort((a, b) => a.agv_id - b.agv_id)
      .map((a) => `${a.agv_id}:${statusLook(a.status?.state, a.online, isStale(a, s.config, now)).tone}:${a.name}`)
      .join("|");
  });
  return useMemo(
    () =>
      key
        ? key.split("|").map((k) => {
            const [id, tone, ...name] = k.split(":");
            return { id: Number(id), tone: tone as Tone, name: name.join(":") };
          })
        : [],
    [key],
  );
}

/** Live label above an AGV: name, battery, task. Re-renders only when those change. */
function AgvLabel({ id, name, tone }: { id: number; name: string; tone: Tone }) {
  const info = useTelemetry((s) => {
    const st = s.agvs[id]?.status;
    const pct = st?.battery?.pct;
    const task = st?.mission?.mission_id ? `${st.mission.mission_id} · ${(st.mission.step ?? 0) + 1}/${st.mission.step_count ?? 0}` : statusLook(st?.state, s.agvs[id]?.online ?? false, false).label;
    return `${pct == null ? "–" : Math.round(pct)}|${task}`;
  });
  const [pct, task] = info.split("|");
  return (
    <Html position={[0, 0.95, 0]} center zIndexRange={[10, 0]} style={{ pointerEvents: "none" }}>
      <div className="flex items-center gap-2 whitespace-nowrap rounded-lg border border-border-strong bg-panel-3/85 px-2 py-1 text-xs shadow-lg backdrop-blur-md">
        <span className="h-2 w-2 rounded-full" style={{ background: STATUS_HEX[tone], boxShadow: `0 0 8px ${STATUS_HEX[tone]}` }} />
        <span className="font-semibold text-fg">{name}</span>
        <span className="font-mono text-muted">{pct} %</span>
        <span className="max-w-40 truncate text-muted">{task}</span>
      </div>
    </Html>
  );
}

const AgvActor = memo(function AgvActor({ info, selected, onPick, onFollow, animate, quality }: {
  info: ActorInfo;
  selected: boolean;
  onPick: (id: number) => void;
  onFollow: (id: number) => void;
  animate: boolean;
  quality: QualitySettings;
}) {
  const group = useRef<THREE.Group>(null);
  const ring = useRef<THREE.Mesh>(null);
  const init = useRef(false);
  const color = STATUS_HEX[info.tone];
  useFrame((state, dt) => {
    const g = group.current;
    const tel = useTelemetry.getState();
    const a = tel.agvs[info.id];
    const p = a?.status?.pose;
    if (!g || !p) return;
    // Extrapolate from the last status with the reported velocity (body frame), then smooth toward it.
    const v = a.status?.velocity;
    const th = p.theta ?? 0;
    const age = a.rx && a.online ? Math.min(0.3, (Date.now() - a.rx) / 1000) : 0;
    const vx = v?.vx ?? 0;
    const vy = v?.vy ?? 0;
    const tx = (p.x ?? 0) + (vx * Math.cos(th) - vy * Math.sin(th)) * age;
    const ty = (p.y ?? 0) + (vx * Math.sin(th) + vy * Math.cos(th)) * age;
    const tTheta = th + (v?.wz ?? 0) * age;
    if (!init.current) {
      g.position.set(tx, 0, -ty);
      g.rotation.y = tTheta;
      init.current = true;
    } else {
      const k = 1 - Math.exp(-Math.min(dt, 0.1) * SMOOTH);
      g.position.x += (tx - g.position.x) * k;
      g.position.z += (-ty - g.position.z) * k;
      let d = tTheta - g.rotation.y;
      d = Math.atan2(Math.sin(d), Math.cos(d));
      g.rotation.y += d * k;
    }
    const r = ring.current;
    if (r) {
      const mat = r.material as THREE.MeshBasicMaterial;
      const pulse = info.tone === "fault" && animate ? 0.5 + 0.5 * Math.sin(state.clock.elapsedTime * 6) : 0.6;
      mat.opacity = info.tone === "fault" ? 0.45 + 0.45 * pulse : selected ? 0.9 : 0.55;
      const s = info.tone === "fault" ? 1 + pulse * 0.12 : 1;
      r.scale.setScalar(s);
    }
  });
  return (
    <group
      ref={group}
      onClick={(e) => {
        e.stopPropagation();
        onPick(info.id);
      }}
      onDoubleClick={(e) => {
        e.stopPropagation();
        onFollow(info.id);
      }}
      onPointerOver={() => (document.body.style.cursor = "pointer")}
      onPointerOut={() => (document.body.style.cursor = "")}
    >
      <AgvModel color={color} agvId={info.id} animate={animate} castShadow={quality.shadows} />
      <mesh ref={ring} rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.008, 0]}>
        <ringGeometry args={[0.46, selected ? 0.6 : 0.53, 56]} />
        <meshBasicMaterial color={selected ? currentAccent() : color} transparent opacity={0.6} toneMapped={false} depthWrite={false} />
      </mesh>
      {info.tone === "fault" && <pointLight color="#ef4444" intensity={2.5} distance={2.2} position={[0, 0.6, 0]} />}
      <AgvLabel id={info.id} name={info.name} tone={info.tone} />
    </group>
  );
});

function agvPosition(id: number): [number, number] | null {
  const p = useTelemetry.getState().agvs[id]?.status?.pose;
  return p ? [p.x ?? 0, p.y ?? 0] : null;
}

/** Camera: animated intro from top-down (the 2D view) to perspective, fly-to on selection, follow mode, reset. */
function CameraRig({ extent, calm, follow, resetSignal, reduced }: { extent: Rect; calm: boolean; follow: number | null; resetSignal: number; reduced: boolean }) {
  const ref = useRef<CameraControls>(null);
  /** The user moved the camera: with `calm` (a growing or measured map) it is not taken away from them. */
  const moved = useRef(false);
  const introDone = useRef(false);
  const selected = useUi((s) => s.selected);
  const cx = (extent[0] + extent[2]) / 2;
  const cy = (extent[1] + extent[3]) / 2;
  const span = Math.max(extent[2] - extent[0], extent[3] - extent[1]);
  const home = useMemo(() => [cx + span * 0.08, span * 0.62, -cy + span * 0.55, cx, 0, -cy] as const, [cx, cy, span]);

  useEffect(() => {
    const c = ref.current;
    if (!c) return;
    if (calm && introDone.current) {
      if (!moved.current) void c.setLookAt(...home, !reduced);
      return;
    }
    introDone.current = true;
    moved.current = false;
    // Start straight above (like the 2D map), then tilt into perspective.
    void c.setLookAt(cx, span * 1.05, -cy + 0.01, cx, 0, -cy, false);
    const t = setTimeout(() => void c.setLookAt(...home, !reduced), 60);
    return () => clearTimeout(t);
  }, [cx, cy, span, home, calm, reduced]);

  useEffect(() => {
    if (!resetSignal) return;
    moved.current = false;
    void ref.current?.setLookAt(...home, !reduced);
  }, [resetSignal, home, reduced]);

  useEffect(() => {
    if (selected == null || follow != null) return;
    const p = agvPosition(selected);
    if (p) void ref.current?.setLookAt(p[0] + FLY_OFFSET[0], FLY_OFFSET[1], -p[1] + FLY_OFFSET[2], p[0], 0.2, -p[1], !reduced);
  }, [selected, follow, reduced]);

  useFrame(() => {
    if (follow == null) return;
    const p = agvPosition(follow);
    if (p) void ref.current?.moveTo(p[0], 0.2, -p[1], false);
  });

  return (
    <CameraControls
      ref={ref}
      makeDefault
      onStart={() => (moved.current = true)}
      minDistance={MIN_DIST}
      maxDistance={MAX_DIST}
      maxPolarAngle={Math.PI * 0.46}
      smoothTime={reduced ? 0 : 0.35}
      draggingSmoothTime={reduced ? 0 : 0.12}
    />
  );
}

/** Shadow maps re-render every n-th frame only (the AGVs move at most 0.5 m/s). */
function ShadowThrottle({ every }: { every: number }) {
  const gl = useThree((s) => s.gl);
  const frame = useRef(0);
  useEffect(() => {
    gl.shadowMap.autoUpdate = every <= 1;
    return () => {
      gl.shadowMap.autoUpdate = true;
    };
  }, [gl, every]);
  useFrame(() => {
    if (every > 1 && frame.current++ % every === 0) gl.shadowMap.needsUpdate = true;
  });
  return null;
}

function SceneBackground({ dark, factory = false }: { dark: boolean; factory?: boolean }) {
  const scene = useThree((s) => s.scene);
  useEffect(() => {
    const c = new THREE.Color(factory ? (dark ? "#141517" : "#d9dbde") : dark ? "#0a0a0a" : "#ececed");
    scene.background = c;
    scene.fog = new THREE.Fog(c, 30, 95);
  }, [dark, factory, scene]);
  return null;
}

function Scene({ graph, grid, extent, dark, follow, setFollow, resetSignal, quality, animate, showPaths, scanFor, floor, live, measured }: {
  graph: RouteGraph | null;
  grid: OccGrid | null;
  extent: Rect;
  dark: boolean;
  follow: number | null;
  setFollow: (id: number | null) => void;
  resetSignal: number;
  quality: QualitySettings;
  animate: boolean;
  showPaths: boolean;
  scanFor: number | null;
  floor: FloorStyle;
  live: number | null;
  measured: boolean;
}) {
  const everyone = useActors();
  // A live map has its own origin: the other AGVs' positions mean nothing on it.
  const actors = live == null ? everyone : everyone.filter((a) => a.id === live);
  const factory = floor === "factory";
  // Factory dressing from the real map, or a synthetic hall around the graph and the AGVs when there is no map.
  const layout = useMemo(() => {
    if (!factory) return null;
    const pts = Object.values(useTelemetry.getState().agvs).flatMap((a) => (a.status?.pose ? [[a.status.pose.x ?? 0, a.status.pose.y ?? 0] as [number, number]] : []));
    return factoryLayout(grid ? mergeRects(grid) : null, grid ? mapExtent(grid.meta) : null, graph, pts);
  }, [factory, grid, graph]);
  const selected = useUi((s) => s.selected);
  const select = useUi((s) => s.select);
  const accent = currentAccent();
  const [x0, y0, x1, y1] = extent;
  return (
    <>
      <SceneBackground dark={dark} factory={factory} />
      {quality.shadows && <ShadowThrottle every={quality.shadowEvery} />}
      <CameraRig extent={layout?.extent ?? extent} calm={measured} follow={follow} resetSignal={resetSignal} reduced={!animate} />
      <hemisphereLight args={[factory ? "#fff6e8" : dark ? "#d4d4d4" : "#ffffff", factory ? "#6a655c" : dark ? "#0a0a0a" : "#d4d4d8", factory ? (dark ? 1.25 : 1.4) : dark ? 0.55 : 1.0]} />
      <directionalLight
        position={[x1 + 6, 18, -(y0 - 6)]}
        intensity={dark ? 1.6 : 2.2}
        castShadow={quality.shadows}
        shadow-mapSize={[quality.shadowMapSize, quality.shadowMapSize]}
        shadow-camera-left={-25}
        shadow-camera-right={25}
        shadow-camera-top={25}
        shadow-camera-bottom={-25}
        shadow-bias={-0.0004}
      />
      {quality.envLights && <StaticEnvironment intensity={dark ? 0.55 : 0.8} />}
      {!factory && (
      <Grid
        position={[(x0 + x1) / 2, 0, -(y0 + y1) / 2]}
        args={[200, 200]}
        cellSize={1}
        sectionSize={5}
        cellThickness={0.6}
        sectionThickness={1}
        cellColor={dark ? "#1a1a1a" : "#dcdce0"}
        sectionColor={dark ? "#2a2a2a" : "#c4c4ca"}
        fadeDistance={80}
        fadeStrength={1.5}
        infiniteGrid
      />
      )}
      {factory && layout ? (
        <FactoryFloor layout={layout} graph={graph} dark={dark} />
      ) : (
        <>
          {/* measured: unexplored space stays empty, so the scanned floor stands out */}
          {!measured && <MapFloor extent={extent} dark={dark} />}
          {grid && measured && <ScannedFloor grid={grid} dark={dark} />}
          {grid && <Walls grid={grid} dark={dark} measured={measured} />}
          {live != null && <Trail agvId={live} color={dark ? "#38bdf8" : "#0369a1"} />}
          <Lanes graph={graph} accent={dark ? "#d4d4d4" : "#27272a"} animate={animate} dark={dark} />
          <Pads graph={graph} dark={dark} />
        </>
      )}
      <LockZones graph={graph} dark={dark} flat={factory} />
      <PassingCorridors graph={graph} animate={animate} />
      {showPaths && actors.filter((a) => a.tone !== "offline").map((a) => <PathRibbon key={a.id} agvId={a.id} color={accent} />)}
      {scanFor != null && <LidarField agvId={scanFor} animate={animate} />}
      {actors.map((a) => (
        <AgvActor key={a.id} info={a} selected={a.id === selected} onPick={(id) => select(id)} onFollow={(id) => setFollow(id)} animate={animate} quality={quality} />
      ))}
      {!quality.shadows && <ContactShadows position={[(x0 + x1) / 2, 0.002, -(y0 + y1) / 2]} scale={Math.max(x1 - x0, y1 - y0) * 1.2} opacity={0.4} blur={2} far={1.5} frames={1} />}
      {quality.particles && animate && <Sparkles count={120} scale={[x1 - x0, 4, y1 - y0]} position={[(x0 + x1) / 2, 2, -(y0 + y1) / 2]} size={1.6} speed={0.25} opacity={0.35} color={accent} />}
      {quality.postprocessing && dark && (
        <EffectComposer multisampling={quality.antialias ? 4 : 0}>
          <Bloom mipmapBlur intensity={0.9} luminanceThreshold={0.85} luminanceSmoothing={0.2} resolutionScale={quality.bloomScale} levels={quality.antialias ? 8 : 5} />
          <Vignette eskil={false} offset={0.25} darkness={0.5} />
        </EffectComposer>
      )}
    </>
  );
}

const LEGEND: { tone: Tone; label: string }[] = [
  { tone: "running", label: "Running" },
  { tone: "idle", label: "Idle" },
  { tone: "warning", label: "Charging / paused" },
  { tone: "fault", label: "Fault / E-stop" },
  { tone: "offline", label: "Offline" },
];

export function FleetScene3D({ className }: { className?: string }) {
  const theme = useUi((s) => s.theme);
  const showPaths = useUi((s) => s.showPaths);
  const showScan = useUi((s) => s.showScan);
  const togglePaths = useUi((s) => s.togglePaths);
  const toggleScan = useUi((s) => s.toggleScan);
  const selected = useUi((s) => s.selected);
  const { settings, reduced } = useQualitySettings();
  const animate = !reduced && !motionReduced();
  const mainMap = useTelemetry((s) => Object.values(s.agvs).find((a) => a.status?.map_id)?.status?.map_id ?? null);
  const live = useMappingAgv();
  const graph = useRouteGraphForMap(live == null ? mainMap : null);
  const { grid, extent, measured } = useSceneMap(mainMap, live);
  const [follow, setFollow] = useState<number | null>(null);
  const [reset, setReset] = useState(0);
  const followName = useTelemetry((s) => (follow != null ? s.agvs[follow]?.name : undefined));
  const dark = theme === "dark";
  // The factory floor is an invented hall: only for a simulated fleet, never where a real AGV drives.
  const floorPref = usePrefs((s) => s.floorStyle);
  const floor: FloorStyle = measured ? "schematic" : floorPref;
  const setFloor = usePrefs((s) => s.setFloorStyle);

  return (
    <div className={cn("glass-1 @container relative overflow-hidden rounded-xl", className)} data-testid="fleet-3d">
      <Canvas
        shadows={settings.shadows}
        dpr={[1, settings.dpr]}
        gl={{ antialias: settings.antialias && !settings.postprocessing, powerPreference: "high-performance", alpha: false }}
        camera={{ fov: 42, near: 0.1, far: 300, position: [15, 30, 0] }}
        onPointerMissed={() => setFollow(null)}
        aria-label="3D fleet view"
        role="img"
      >
        <Scene
          graph={live == null ? (graph.data ?? null) : null}
          grid={grid}
          extent={extent}
          dark={dark}
          follow={follow}
          setFollow={setFollow}
          resetSignal={reset}
          quality={settings}
          animate={animate}
          showPaths={showPaths}
          scanFor={showScan ? selected : null}
          floor={floor}
          live={live}
          measured={measured}
        />
      </Canvas>

      <div className="absolute right-3 top-3 flex gap-1.5">
        {!measured && (
          <Button size="sm" variant="toggle" onClick={() => setFloor(floor === "factory" ? "schematic" : "factory")} aria-pressed={floor === "factory"} title="Realistic factory floor (synthetic when there is no floor map) or the schematic map">
            <Factory className="h-4 w-4" aria-hidden /> <span className="@max-[780px]:sr-only">Factory</span>
          </Button>
        )}
        <Button size="sm" variant="toggle" onClick={togglePaths} aria-pressed={showPaths}>
          <Route className="h-4 w-4" aria-hidden /> <span className="@max-[780px]:sr-only">Paths</span>
        </Button>
        <Button size="sm" variant="toggle" onClick={toggleScan} aria-pressed={showScan} title="LiDAR scan of the selected AGV">
          <Radar className="h-4 w-4" aria-hidden /> <span className="@max-[780px]:sr-only">LiDAR</span>
        </Button>
        <Button size="sm" disabled={selected == null} onClick={() => selected != null && setFollow(follow === selected ? null : selected)} aria-pressed={follow != null} title="Follow the selected AGV (or double-click it)">
          <Video className="h-4 w-4" aria-hidden /> <span className="@max-[780px]:sr-only">Follow</span>
        </Button>
        <Button
          size="sm"
          onClick={() => {
            setFollow(null);
            setReset((r) => r + 1);
          }}
          aria-label="Reset view"
          title="Reset view"
        >
          <Crosshair className="h-4 w-4" aria-hidden />
        </Button>
      </div>

      {floor === "factory" && !grid && (
        <div className="absolute bottom-12 left-3 rounded-md border border-border bg-panel-3/90 px-2.5 py-1 text-xs text-muted">
          No floor map yet: synthetic factory layout around the route graph
        </div>
      )}
      {measured && (live != null || !grid) && (
        <div className="absolute bottom-12 left-3 rounded-md border border-border bg-panel-3/90 px-2.5 py-1 text-xs text-muted" role="status">
          {live == null ? "No map yet: start mapping in Map Studio" : grid ? "Live map: walls and floor as the LiDAR measures them" : "Mapping started: waiting for the first map"}
        </div>
      )}
      {follow != null && (
        <div className="absolute left-1/2 top-3 flex -translate-x-1/2 items-center gap-2 rounded-full border border-border-strong bg-panel-3 px-3 py-1.5 text-sm shadow-lg backdrop-blur">
          <LocateFixed className="h-4 w-4 text-fg" aria-hidden />
          Following <strong>{followName}</strong>
          <button type="button" className="ml-1 rounded-md px-2 text-xs text-muted hover:bg-panel-2 hover:text-fg" onClick={() => setFollow(null)}>
            Stop
          </button>
        </div>
      )}

      <ul className="absolute bottom-3 left-3 flex flex-wrap gap-x-3 gap-y-1 rounded-lg border border-border bg-panel-3/80 px-3 py-1.5 text-xs text-muted backdrop-blur @max-[700px]:hidden" aria-label="Status colours">
        {LEGEND.map((l) => (
          <li key={l.tone} className="flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full" style={{ background: STATUS_HEX[l.tone], boxShadow: `0 0 6px ${STATUS_HEX[l.tone]}` }} aria-hidden />
            {l.label}
          </li>
        ))}
      </ul>
      <p className="pointer-events-none absolute left-3 top-14 text-xs text-subtle @max-[900px]:hidden">Drag to orbit · right-drag to pan · wheel to zoom · double-click an AGV to follow</p>
    </div>
  );
}
