// Where the backend is. The desktop app (Tauri) and a local browser talk to 127.0.0.1:8470; a browser on
// another LAN device (optional LAN access) talks to the PC it loaded the UI from.

export const BACKEND_PORT = 8470;
const LOCAL_HOSTS = new Set(["", "localhost", "127.0.0.1", "tauri.localhost", "[::1]"]);

export function apiBase(loc: Pick<Location, "hostname" | "protocol"> = window.location): string {
  const override = import.meta.env.VITE_FCS_API as string | undefined;
  if (override) return override.replace(/\/$/, "");
  const host = LOCAL_HOSTS.has(loc.hostname) || loc.protocol === "tauri:" ? "127.0.0.1" : loc.hostname;
  return `http://${host}:${BACKEND_PORT}`;
}

export function wsBase(loc?: Pick<Location, "hostname" | "protocol">): string {
  return apiBase(loc).replace(/^http/, "ws");
}

/** Safety limits mirrored from fleet_api.limits (the AGV and backend enforce them again). */
export const LIMITS = {
  manualMaxSpeedMs: 0.3,
  maxYawRateRadS: 1.0,
  maxSpeedMs: 0.5,
  deadmanTimeoutMs: 300,
  teleopHz: 20,
} as const;
