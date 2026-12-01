// Procedural 3D model of our AGV, built in code (no downloaded models): 600 x 450 mm two-level steel body (lower
// chassis with side panels, top load deck with a folded lip and an anti-slip mat), black-and-yellow hazard strip,
// two steered hub wheels at the side midpoints that steer and spin from live telemetry, four swivel casters, an
// RPLIDAR puck on the lower level with a rotating scan glow, two front webcams, an LED strip in the state colour, a
// single-light signal tower, red E-stop buttons, eight sonars and the bumpers.
//
// Frames: three.js Y up; the model's local X is the AGV's forward axis and local -Z its left (map +y), so a map
// heading theta is rotation.y = theta. Units are metres.
import { useFrame } from "@react-three/fiber";
import { memo, useMemo, useRef } from "react";
import * as THREE from "three";

import { useTelemetry } from "../api/telemetry";

export const BODY_L = 0.6;
export const BODY_W = 0.45;
const WHEEL_R = 0.08;
const WHEEL_W = 0.05;
const CHASSIS_Y0 = 0.07;
const CHASSIS_Y1 = 0.27;
const DECK_Y = 0.285;
const CASTER_R = 0.035;
const HUB_Y = WHEEL_R;
const HUB_Z = BODY_W / 2 - 0.012; // wheels sit in the side-panel recesses
const CASTERS: [number, number][] = [
  [0.22, 0.16],
  [0.22, -0.16],
  [-0.22, 0.16],
  [-0.22, -0.16],
];
const SONARS: [number, number, number][] = [
  // x, y (map frame, left +), yaw
  [0.3, 0.12, 0],
  [0.3, -0.12, 0],
  [0.12, 0.225, Math.PI / 2],
  [-0.12, 0.225, Math.PI / 2],
  [0.12, -0.225, -Math.PI / 2],
  [-0.12, -0.225, -Math.PI / 2],
  [-0.3, 0.12, Math.PI],
  [-0.3, -0.12, Math.PI],
];

export type Hotspot = "wheel" | "lidar" | "sonar" | "bumper" | "battery" | "camera" | "steering" | "estop" | "imu";

/** Live inputs for the moving parts (read every frame; no React re-render). */
export interface AgvMotion {
  /** Body-frame velocity (m/s, rad/s). */
  vx: number;
  vy: number;
  wz: number;
  /** Steering of the two hub wheels (rad), or null to derive from the velocity. */
  steering: [number, number] | null;
}

const ZERO: AgvMotion = { vx: 0, vy: 0, wz: 0, steering: null };

/** Motion of one AGV from the telemetry store. */
export function motionOf(agvId: number): AgvMotion {
  const st = useTelemetry.getState().agvs[agvId]?.status;
  if (!st) return ZERO;
  const v = st.velocity;
  const s = st.steering_rad;
  return {
    vx: v?.vx ?? 0,
    vy: v?.vy ?? 0,
    wz: v?.wz ?? 0,
    steering: s && s.length > 0 ? [s[0] ?? 0, s[1] ?? s[0] ?? 0] : null,
  };
}

/** Wheel velocity (body frame) of a point at (px, py) on a rigid body moving with (vx, vy, wz). */
export function pointVelocity(m: AgvMotion, px: number, py: number): [number, number] {
  return [m.vx - m.wz * py, m.vy + m.wz * px];
}

// --- shared assets (one set for every AGV in a scene) -----------------------------------------------------------

function stripeTexture(): THREE.Texture {
  const c = document.createElement("canvas");
  c.width = 64;
  c.height = 16;
  const g = c.getContext("2d");
  if (g) {
    g.fillStyle = "#111";
    g.fillRect(0, 0, 64, 16);
    g.fillStyle = "#facc15";
    for (let x = -16; x < 80; x += 16) {
      g.beginPath();
      g.moveTo(x, 16);
      g.lineTo(x + 8, 0);
      g.lineTo(x + 16, 0);
      g.lineTo(x + 8, 16);
      g.fill();
    }
  }
  const t = new THREE.CanvasTexture(c);
  t.wrapS = THREE.RepeatWrapping;
  t.colorSpace = THREE.SRGBColorSpace;
  t.repeat.set(6, 1);
  return t;
}

function matTexture(): THREE.Texture {
  const c = document.createElement("canvas");
  c.width = 64;
  c.height = 64;
  const g = c.getContext("2d");
  if (g) {
    g.fillStyle = "#15181d";
    g.fillRect(0, 0, 64, 64);
    g.fillStyle = "#23272e";
    for (let y = 0; y < 64; y += 16)
      for (let x = 0; x < 64; x += 16) {
        const o = (y / 16) % 2 ? 8 : 0;
        g.fillRect(x + o + 2, y + 6, 10, 3);
        g.fillRect(x + o + 6, y + 2, 3, 10);
      }
  }
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(5, 4);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

let shared: ReturnType<typeof makeShared> | null = null;

function makeShared() {
  const metal = new THREE.MeshStandardMaterial({ color: "#a7b0ba", metalness: 0.85, roughness: 0.32 });
  const frame = new THREE.MeshStandardMaterial({ color: "#2b3442", metalness: 0.35, roughness: 0.55 });
  const panel = new THREE.MeshStandardMaterial({ color: "#1d242e", metalness: 0.3, roughness: 0.6 });
  const rubber = new THREE.MeshStandardMaterial({ color: "#0d0f12", metalness: 0, roughness: 0.95 });
  const hub = new THREE.MeshStandardMaterial({ color: "#d1d6dc", metalness: 0.9, roughness: 0.25 });
  const mat = new THREE.MeshStandardMaterial({ map: matTexture(), roughness: 0.9, metalness: 0.05 });
  const stripe = new THREE.MeshStandardMaterial({ map: stripeTexture(), roughness: 0.6 });
  const glass = new THREE.MeshPhysicalMaterial({ color: "#0b0f14", roughness: 0.1, metalness: 0.2, clearcoat: 1 });
  const red = new THREE.MeshStandardMaterial({ color: "#dc2626", emissive: "#7f1d1d", emissiveIntensity: 0.4, roughness: 0.35 });
  const yellow = new THREE.MeshStandardMaterial({ color: "#facc15", roughness: 0.5 });
  const sonar = new THREE.MeshStandardMaterial({ color: "#c0c7cf", metalness: 0.6, roughness: 0.4 });
  const box = (x: number, y: number, z: number) => new THREE.BoxGeometry(x, y, z);
  return {
    metal,
    frame,
    panel,
    rubber,
    hub,
    mat,
    stripe,
    glass,
    red,
    yellow,
    sonar,
    g: {
      chassis: box(BODY_L - 0.04, CHASSIS_Y1 - CHASSIS_Y0, BODY_W - 0.04),
      sidePanel: box(BODY_L - 0.12, 0.13, 0.008),
      endPanel: box(0.008, 0.13, BODY_W - 0.1),
      deck: box(BODY_L, 0.012, BODY_W),
      lipLong: box(BODY_L, 0.03, 0.012),
      lipShort: box(0.012, 0.03, BODY_W),
      mat: box(BODY_L - 0.08, 0.006, BODY_W - 0.08),
      ledLong: box(BODY_L - 0.06, 0.012, 0.006),
      ledShort: box(0.006, 0.012, BODY_W - 0.06),
      bumper: box(0.03, 0.05, BODY_W - 0.06),
      wheel: new THREE.CylinderGeometry(WHEEL_R, WHEEL_R, WHEEL_W, 28).rotateX(Math.PI / 2),
      wheelHub: new THREE.CylinderGeometry(WHEEL_R * 0.55, WHEEL_R * 0.55, WHEEL_W + 0.004, 20).rotateX(Math.PI / 2),
      spoke: box(WHEEL_R * 1.0, 0.012, WHEEL_W + 0.008),
      fork: box(0.03, 0.04, 0.03),
      caster: new THREE.CylinderGeometry(CASTER_R, CASTER_R, 0.022, 16).rotateX(Math.PI / 2),
      lidarBase: new THREE.CylinderGeometry(0.038, 0.04, 0.025, 28),
      lidarTop: new THREE.CylinderGeometry(0.034, 0.036, 0.022, 28),
      lidarGlow: new THREE.RingGeometry(0.045, 0.32, 48, 1, 0, Math.PI / 5).rotateX(-Math.PI / 2),
      cam: box(0.025, 0.028, 0.06),
      lens: new THREE.CylinderGeometry(0.009, 0.009, 0.01, 16).rotateZ(Math.PI / 2),
      pole: new THREE.CylinderGeometry(0.008, 0.008, 0.2, 10),
      lamp: new THREE.CylinderGeometry(0.022, 0.022, 0.05, 20),
      estopBase: new THREE.CylinderGeometry(0.022, 0.024, 0.012, 20),
      estopCap: new THREE.CylinderGeometry(0.018, 0.02, 0.016, 20),
      sonar: new THREE.CylinderGeometry(0.013, 0.013, 0.012, 16).rotateZ(Math.PI / 2),
      battery: box(0.28, 0.1, 0.008),
    },
  };
}

function useShared() {
  shared ??= makeShared();
  return shared;
}

const HOT = new THREE.Color("#ef4444");

interface AgvModelProps {
  /** State colour (LED strip, tower light). */
  color: string;
  /** Telemetry source for steering / wheels / casters; omit for a static model. */
  agvId?: number;
  /** Explicit motion source (overrides agvId), e.g. a demo animation. */
  motion?: () => AgvMotion;
  /** Component to highlight (diagnostics / calibration): glows and pulses red. */
  hotspot?: Hotspot | null;
  /** Spin the LiDAR glow and pulse lights (off with reduced motion). */
  animate?: boolean;
  /** LED brightness (bloom picks up values > 1). */
  ledIntensity?: number;
  castShadow?: boolean;
}

/** One AGV. Memoized: re-renders only when its colour / hotspot change; motion is read per frame. */
export const AgvModel = memo(function AgvModel({ color, agvId, motion, hotspot = null, animate = true, ledIntensity = 2.2, castShadow = true }: AgvModelProps) {
  const S = useShared();
  const led = useMemo(() => new THREE.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: ledIntensity, toneMapped: false }), [color, ledIntensity]);
  const lidarGlow = useMemo(
    () => new THREE.MeshBasicMaterial({ color: "#ef4444", transparent: true, opacity: 0.22, depthWrite: false, side: THREE.DoubleSide, blending: THREE.AdditiveBlending }),
    [],
  );
  // Hotspot materials: clones with a red emissive pulse, only for the highlighted part.
  const hot = useMemo(() => new THREE.MeshStandardMaterial({ color: "#7f1d1d", emissive: HOT, emissiveIntensity: 1.5, toneMapped: false, roughness: 0.4 }), []);

  const steerL = useRef<THREE.Group>(null);
  const steerR = useRef<THREE.Group>(null);
  const spinL = useRef<THREE.Group>(null);
  const spinR = useRef<THREE.Group>(null);
  const casters = useRef<(THREE.Group | null)[]>([]);
  const lidar = useRef<THREE.Group>(null);
  const spin = useRef({ l: 0, r: 0, lidar: 0, steer: [0, 0] as [number, number], caster: [0, 0, 0, 0] });

  useFrame((state, dt) => {
    const d = Math.min(dt, 0.05);
    const m = motion ? motion() : agvId != null ? motionOf(agvId) : ZERO;
    const s = spin.current;
    // Hub wheels: steer to the reported angle (or the wheel's velocity direction) and roll at |v| / R.
    const wl = pointVelocity(m, 0, BODY_W / 2);
    const wr = pointVelocity(m, 0, -BODY_W / 2);
    const fold = (a: number) => (a > Math.PI / 2 ? a - Math.PI : a < -Math.PI / 2 ? a + Math.PI : a);
    const moving = (v: [number, number]) => Math.hypot(v[0], v[1]) > 0.01;
    const targetL = m.steering ? m.steering[0] : moving(wl) ? fold(Math.atan2(wl[1], wl[0])) : s.steer[0];
    const targetR = m.steering ? m.steering[1] : moving(wr) ? fold(Math.atan2(wr[1], wr[0])) : s.steer[1];
    const k = 1 - Math.exp(-d * 10);
    s.steer[0] += (targetL - s.steer[0]) * k;
    s.steer[1] += (targetR - s.steer[1]) * k;
    const roll = (v: [number, number], steer: number) => (v[0] * Math.cos(steer) + v[1] * Math.sin(steer)) / WHEEL_R;
    s.l += roll(wl, s.steer[0]) * d;
    s.r += roll(wr, s.steer[1]) * d;
    if (steerL.current) steerL.current.rotation.y = s.steer[0];
    if (steerR.current) steerR.current.rotation.y = s.steer[1];
    if (spinL.current) spinL.current.rotation.z = -s.l;
    if (spinR.current) spinR.current.rotation.z = -s.r;
    // Casters swivel to trail their own velocity.
    CASTERS.forEach(([cx, cy], i) => {
      const v = pointVelocity(m, cx, cy);
      const g = casters.current[i];
      if (!g) return;
      if (Math.hypot(v[0], v[1]) > 0.01) {
        const target = Math.atan2(v[1], v[0]);
        let diff = target - (s.caster[i] ?? 0);
        diff = Math.atan2(Math.sin(diff), Math.cos(diff));
        s.caster[i] = (s.caster[i] ?? 0) + diff * (1 - Math.exp(-d * 6));
      }
      g.rotation.y = s.caster[i] ?? 0;
    });
    if (animate) {
      s.lidar += d * 6;
      if (lidar.current) lidar.current.rotation.y = s.lidar;
      if (hotspot) hot.emissiveIntensity = 1.1 + Math.sin(state.clock.elapsedTime * 6) * 0.8;
    }
  });

  const m = (part: Hotspot, normal: THREE.Material) => (hotspot === part ? hot : normal);
  const shadow = { castShadow, receiveShadow: false };

  return (
    <group>
      {/* Lower chassis with recessed side and end panels */}
      <mesh geometry={S.g.chassis} material={m("imu", S.frame)} position={[0, (CHASSIS_Y0 + CHASSIS_Y1) / 2, 0]} {...shadow} />
      <mesh geometry={S.g.sidePanel} material={S.panel} position={[0, 0.19, -(BODY_W / 2 - 0.016)]} />
      <mesh geometry={S.g.sidePanel} material={S.panel} position={[0, 0.19, BODY_W / 2 - 0.016]} />
      <mesh geometry={S.g.endPanel} material={S.panel} position={[-(BODY_L / 2 - 0.016), 0.19, 0]} />
      {/* Battery hatch (side panel) */}
      <mesh geometry={S.g.battery} material={m("battery", S.metal)} position={[-0.08, 0.17, -(BODY_W / 2 - 0.01)]} />
      {/* Bumpers front and rear */}
      <mesh geometry={S.g.bumper} material={m("bumper", S.rubber)} position={[BODY_L / 2 - 0.01, 0.11, 0]} />
      <mesh geometry={S.g.bumper} material={m("bumper", S.rubber)} position={[-(BODY_L / 2 - 0.01), 0.11, 0]} />
      {/* LED strip around the body */}
      <mesh geometry={S.g.ledLong} material={led} position={[0, 0.235, -(BODY_W / 2 - 0.018)]} />
      <mesh geometry={S.g.ledLong} material={led} position={[0, 0.235, BODY_W / 2 - 0.018]} />
      <mesh geometry={S.g.ledShort} material={led} position={[BODY_L / 2 - 0.018, 0.235, 0]} />
      <mesh geometry={S.g.ledShort} material={led} position={[-(BODY_L / 2 - 0.018), 0.235, 0]} />
      {/* Top load deck: plate, folded lip with the hazard strip, anti-slip mat */}
      <mesh geometry={S.g.deck} material={S.metal} position={[0, DECK_Y, 0]} {...shadow} />
      <mesh geometry={S.g.lipLong} material={S.stripe} position={[0, DECK_Y + 0.006, -(BODY_W / 2)]} />
      <mesh geometry={S.g.lipLong} material={S.stripe} position={[0, DECK_Y + 0.006, BODY_W / 2]} />
      <mesh geometry={S.g.lipShort} material={S.stripe} position={[BODY_L / 2, DECK_Y + 0.006, 0]} />
      <mesh geometry={S.g.lipShort} material={S.stripe} position={[-(BODY_L / 2), DECK_Y + 0.006, 0]} />
      <mesh geometry={S.g.mat} material={S.mat} position={[0, DECK_Y + 0.009, 0]} />

      {/* Steered hub wheels at the side midpoints */}
      {(
        [
          [steerL, spinL, -HUB_Z],
          [steerR, spinR, HUB_Z],
        ] as const
      ).map(([steer, sp, z], i) => (
        <group key={i} ref={steer} position={[0, HUB_Y, z]}>
          <group ref={sp}>
            <mesh geometry={S.g.wheel} material={m("wheel", S.rubber)} {...shadow} />
            <mesh geometry={S.g.wheelHub} material={m("steering", S.hub)} />
            <mesh geometry={S.g.spoke} material={S.frame} />
            <mesh geometry={S.g.spoke} material={S.frame} rotation={[0, 0, Math.PI / 2]} />
          </group>
        </group>
      ))}

      {/* Swivel casters */}
      {CASTERS.map(([cx, cy], i) => (
        <group key={i} position={[cx, 0, -cy]}>
          <group
            ref={(g) => {
              casters.current[i] = g;
            }}
          >
            <mesh geometry={S.g.fork} material={S.metal} position={[0, CASTER_R + 0.03, 0]} />
            <mesh geometry={S.g.caster} material={S.rubber} position={[-0.015, CASTER_R, 0]} />
          </group>
        </group>
      ))}

      {/* RPLIDAR on the lower level, front, with a rotating scan glow */}
      <group position={[BODY_L / 2 - 0.05, CHASSIS_Y1 - 0.012, 0]}>
        <mesh geometry={S.g.lidarBase} material={m("lidar", S.panel)} />
        <group ref={lidar} position={[0, 0.022, 0]}>
          <mesh geometry={S.g.lidarTop} material={m("lidar", S.glass)} />
          {animate && <mesh geometry={S.g.lidarGlow} material={lidarGlow} position={[0, 0.002, 0]} />}
        </group>
      </group>

      {/* Two webcams at the front */}
      {[0.13, -0.13].map((z) => (
        <group key={z} position={[BODY_L / 2 + 0.005, 0.25, z]}>
          <mesh geometry={S.g.cam} material={m("camera", S.panel)} />
          <mesh geometry={S.g.lens} material={S.glass} position={[0.015, 0, 0]} />
        </group>
      ))}

      {/* Sonars */}
      {SONARS.map(([x, y, yaw], i) => (
        <mesh key={i} geometry={S.g.sonar} material={m("sonar", S.sonar)} position={[x, 0.15, -y]} rotation={[0, yaw, 0]} />
      ))}

      {/* Signal tower (single light) at the rear left corner */}
      <group position={[-(BODY_L / 2 - 0.04), DECK_Y, -(BODY_W / 2 - 0.04)]}>
        <mesh geometry={S.g.pole} material={S.metal} position={[0, 0.1, 0]} />
        <mesh geometry={S.g.lamp} material={led} position={[0, 0.225, 0]} />
      </group>

      {/* E-stop buttons on the rear corners */}
      {[-(BODY_W / 2 - 0.05), BODY_W / 2 - 0.05].map((z) => (
        <group key={z} position={[-(BODY_L / 2 - 0.08), DECK_Y + 0.012, z]}>
          <mesh geometry={S.g.estopBase} material={S.yellow} />
          <mesh geometry={S.g.estopCap} material={m("estop", S.red)} position={[0, 0.014, 0]} />
        </group>
      ))}
    </group>
  );
});
