// Cockpit backdrop when no camera picture is available (no camera, stream starting, simulator): a chase camera in the
// digital twin, 3 m behind and above the driven AGV, looking ahead. Same floor, walls, lanes and AGVs as the twin.
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useEffect, useRef, useState } from "react";
import * as THREE from "three";

import { useAuth } from "../api/auth";
import { useRouteGraphForMap } from "../api/queries";
import { isStale, useTelemetry } from "../api/telemetry";
import { STATUS_HEX } from "../design-system/tokens";
import { fetchOccupancy, mapExtent, mergeRects, type OccGrid } from "../map/mapData";
import { motionReduced, usePrefs } from "../prefs";
import { useMemo } from "react";
import { statusLook } from "../status";
import { AgvModel } from "./AgvModel";
import { useQualitySettings } from "./quality";
import { factoryLayout } from "./factory";
import { FactoryFloor } from "./FactoryScene";
import { Lanes, MapFloor, Pads, Walls } from "./SceneParts";
import { StaticEnvironment } from "./StaticEnvironment";

const BEHIND_M = 2.4;
const HEIGHT_M = 1.25;
const AHEAD_M = 3;
const SMOOTH = 8;

function Actor({ id, color }: { id: number; color: string }) {
  const g = useRef<THREE.Group>(null);
  const init = useRef(false);
  useFrame((_, dt) => {
    const p = useTelemetry.getState().agvs[id]?.status?.pose;
    if (!g.current || !p) return;
    const k = init.current ? 1 - Math.exp(-Math.min(dt, 0.1) * SMOOTH) : 1;
    init.current = true;
    g.current.position.x += ((p.x ?? 0) - g.current.position.x) * k;
    g.current.position.z += (-(p.y ?? 0) - g.current.position.z) * k;
    let d = (p.theta ?? 0) - g.current.rotation.y;
    d = Math.atan2(Math.sin(d), Math.cos(d));
    g.current.rotation.y += d * k;
  });
  return (
    <group ref={g}>
      <AgvModel color={color} agvId={id} castShadow={false} />
    </group>
  );
}

function ChaseCamera({ agvId }: { agvId: number }) {
  const camera = useThree((s) => s.camera);
  const look = useRef(new THREE.Vector3());
  useFrame((_, dt) => {
    const p = useTelemetry.getState().agvs[agvId]?.status?.pose;
    if (!p) return;
    const th = p.theta ?? 0;
    const x = p.x ?? 0;
    const y = p.y ?? 0;
    const target = new THREE.Vector3(x - Math.cos(th) * BEHIND_M, HEIGHT_M, -(y - Math.sin(th) * BEHIND_M));
    const k = 1 - Math.exp(-Math.min(dt, 0.1) * 4);
    camera.position.lerp(target, k);
    look.current.lerp(new THREE.Vector3(x + Math.cos(th) * AHEAD_M, 0.2, -(y + Math.sin(th) * AHEAD_M)), k);
    camera.lookAt(look.current);
  });
  return null;
}

function Background({ color }: { color: string }) {
  const scene = useThree((s) => s.scene);
  useEffect(() => {
    const c = new THREE.Color(color);
    scene.background = c;
    scene.fog = new THREE.Fog(c, 8, 40);
  }, [color, scene]);
  return null;
}

export function ChaseView({ agvId, className }: { agvId: number; className?: string }) {
  const token = useAuth((s) => s.token);
  const mapId = useTelemetry((s) => s.agvs[agvId]?.status?.map_id ?? null);
  const graph = useRouteGraphForMap(mapId);
  const [grid, setGrid] = useState<OccGrid | null>(null);
  const ids = useTelemetry((s) => {
    const now = Date.now();
    return Object.values(s.agvs)
      .filter((a) => a.status?.pose)
      .map((a) => `${a.agv_id}:${statusLook(a.status?.state, a.online, isStale(a, s.config, now)).tone}`)
      .join("|");
  });
  const { settings } = useQualitySettings();
  const animate = !motionReduced();
  useEffect(() => {
    if (!mapId || !token) return;
    const ctl = new AbortController();
    void fetchOccupancy(mapId, token, ctl.signal).then(setGrid).catch(() => undefined);
    return () => ctl.abort();
  }, [mapId, token]);
  const extent = grid ? mapExtent(grid.meta) : ([0, 0, 30, 20] as [number, number, number, number]);
  const factory = usePrefs((s) => s.floorStyle) === "factory";
  const layout = useMemo(() => {
    if (!factory) return null;
    const pts = Object.values(useTelemetry.getState().agvs).flatMap((a) => (a.status?.pose ? [[a.status.pose.x ?? 0, a.status.pose.y ?? 0] as [number, number]] : []));
    return factoryLayout(grid ? mergeRects(grid) : null, grid ? mapExtent(grid.meta) : null, graph.data ?? null, pts);
  }, [factory, grid, graph.data]);
  return (
    <div className={className}>
      <Canvas dpr={[1, Math.min(settings.dpr, 1.25)]} camera={{ fov: 62, near: 0.05, far: 120, position: [0, 2, 0] }} gl={{ antialias: true }} aria-label="Chase view of the driven AGV" role="img">
        <Background color={factory ? "#141517" : "#0a0a0a"} />
        <hemisphereLight args={[factory ? "#fff6e8" : "#d4d4d4", factory ? "#6a655c" : "#0a0a0a", factory ? 1.3 : 0.7]} />
        <directionalLight position={[10, 15, 5]} intensity={factory ? 1.9 : 1.6} />
        {settings.envLights && <StaticEnvironment intensity={0.5} />}
        {layout ? (
          <FactoryFloor layout={layout} graph={graph.data ?? null} dark />
        ) : (
          <>
            <MapFloor extent={extent} dark />
            {grid && <Walls grid={grid} dark />}
            <Lanes graph={graph.data ?? null} accent="#d4d4d4" animate={animate} />
            <Pads graph={graph.data ?? null} dark />
          </>
        )}
        {ids &&
          ids.split("|").map((k) => {
            const [id, tone] = k.split(":");
            return <Actor key={id} id={Number(id)} color={STATUS_HEX[(tone ?? "idle") as keyof typeof STATUS_HEX]} />;
          })}
        <ChaseCamera agvId={agvId} />
      </Canvas>
    </div>
  );
}
