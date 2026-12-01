// Which part of the AGV an alarm / fault code points at (3D hotspots on AGV Detail and Diagnostics). Pure; codes
// come from fleet_api.faults (e.g. LIDAR-FAIL, BUMPER, MOTOR-FAULT, SONAR-STOP, BATTERY-LOW, ESTOP-A).
import type { Hotspot } from "./AgvModel";

const RULES: [RegExp, Hotspot][] = [
  [/LIDAR|SCAN/, "lidar"],
  [/BUMPER/, "bumper"],
  [/SONAR/, "sonar"],
  [/STEER|HOMING|HOME/, "steering"],
  [/MOTOR|WHEEL|HUB|RS485|DRIVE/, "wheel"],
  [/BATTERY|CHARG|POWER|VOLT/, "battery"],
  [/CAMERA|VIDEO/, "camera"],
  [/ESTOP|E-STOP/, "estop"],
  [/IMU|GYRO/, "imu"],
];

export function hotspotFor(code: string): Hotspot | null {
  const c = code.toUpperCase();
  return RULES.find(([re]) => re.test(c))?.[1] ?? null;
}

/** The most important hotspot of a set of codes (first match in severity order as given). */
export function firstHotspot(codes: readonly string[]): Hotspot | null {
  for (const c of codes) {
    const h = hotspotFor(c);
    if (h) return h;
  }
  return null;
}

export const HOTSPOT_LABEL: Record<Hotspot, string> = {
  wheel: "Hub wheel / motor",
  lidar: "LiDAR",
  sonar: "Sonars",
  bumper: "Bumpers",
  battery: "Battery",
  camera: "Cameras",
  steering: "Steering module",
  estop: "E-stop buttons",
  imu: "IMU (inside the chassis)",
};
