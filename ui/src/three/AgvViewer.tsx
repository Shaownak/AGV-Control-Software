// A single AGV on a studio floor: the live mirror on AGV Detail (steering and wheels from telemetry, rotatable), the
// fault-hotspot view in Diagnostics and the "which part" illustration in Tuning. Lazy-loaded with three.js.
import { ContactShadows, OrbitControls } from "@react-three/drei";
import { Canvas } from "@react-three/fiber";
import { Bloom, EffectComposer } from "@react-three/postprocessing";
import { useMemo } from "react";

import { useTelemetry } from "../api/telemetry";
import { STATUS_HEX } from "../design-system/tokens";
import { cn } from "../lib/utils";
import { motionReduced } from "../prefs";
import { statusLook } from "../status";
import { useUi } from "../store";
import { AgvModel, type AgvMotion, type Hotspot } from "./AgvModel";
import { useQualitySettings } from "./quality";
import { StaticEnvironment } from "./StaticEnvironment";

export interface AgvViewerProps {
  agvId?: number | null;
  hotspot?: Hotspot | null;
  /** Demo motion when there is no AGV (showcase, tuning illustrations). */
  demo?: boolean;
  className?: string;
  label?: string;
  autoRotate?: boolean;
}

function demoMotion(): AgvMotion {
  const t = performance.now() / 1000;
  return { vx: 0.25 * Math.cos(t * 0.5), vy: 0.15 * Math.sin(t * 0.35), wz: 0.2 * Math.sin(t * 0.25), steering: null };
}

export function AgvViewer({ agvId = null, hotspot = null, demo = false, className, label = "3D model of the AGV", autoRotate = true }: AgvViewerProps) {
  const theme = useUi((s) => s.theme);
  const tone = useTelemetry((s) => {
    if (agvId == null) return demo ? "running" : "idle";
    const a = s.agvs[agvId];
    return statusLook(a?.status?.state, a?.online ?? false, false).tone;
  });
  const { settings, reduced } = useQualitySettings();
  const animate = !reduced && !motionReduced();
  const dark = theme === "dark";
  const motion = useMemo(() => (demo && agvId == null ? demoMotion : undefined), [demo, agvId]);
  return (
    <div className={cn("relative overflow-hidden", className)}>
      <Canvas dpr={[1, settings.dpr]} camera={{ fov: 30, position: [1.75, 1.2, 1.85], near: 0.05, far: 50 }} gl={{ antialias: !settings.postprocessing || settings.antialias, alpha: true }} aria-label={label} role="img">
        <hemisphereLight args={[dark ? "#d4d4d4" : "#ffffff", dark ? "#0a0a0a" : "#d4d4d8", dark ? 0.6 : 1.1]} />
        <directionalLight position={[2, 3, 1.5]} intensity={dark ? 2 : 2.6} />
        <directionalLight position={[-2, 1.5, -2]} intensity={0.6} color="#ffffff" />
        {settings.envLights && <StaticEnvironment intensity={dark ? 0.7 : 0.9} />}
        <group position={[0, 0, 0]}>
          <AgvModel color={STATUS_HEX[tone]} agvId={agvId ?? undefined} motion={motion} hotspot={hotspot} animate={animate} castShadow={false} />
        </group>
        <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.001, 0]}>
          <circleGeometry args={[1.1, 64]} />
          <meshStandardMaterial color={dark ? "#141414" : "#e4e4e7"} transparent opacity={dark ? 0.9 : 0.55} />
        </mesh>
        <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.001, 0]}>
          <ringGeometry args={[0.52, 0.56, 64]} />
          <meshBasicMaterial color={STATUS_HEX[tone]} transparent opacity={0.7} toneMapped={false} />
        </mesh>
        <ContactShadows position={[0, 0.002, 0]} scale={2.4} opacity={dark ? 0.7 : 0.45} blur={2.2} far={0.8} frames={animate ? Infinity : 1} />
        <OrbitControls makeDefault enablePan={false} minDistance={0.9} maxDistance={4} maxPolarAngle={Math.PI * 0.49} autoRotate={autoRotate && animate && agvId == null} autoRotateSpeed={0.6} target={[0, 0.18, 0]} />
        {settings.postprocessing && dark && (
          <EffectComposer multisampling={settings.antialias ? 4 : 0}>
            <Bloom mipmapBlur intensity={0.8} luminanceThreshold={0.85} resolutionScale={settings.bloomScale} />
          </EffectComposer>
        )}
      </Canvas>
    </div>
  );
}
