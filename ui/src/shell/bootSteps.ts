// Real startup progress for the boot splash (UI.4): each step finishes when its work is done, not on a timer.
import { useAuth } from "../api/auth";
import { apiBase } from "../lib/config";

export type StepState = "pending" | "active" | "done" | "warn";

export interface BootStep {
  id: "services" | "network" | "discover" | "maps";
  label: string;
  state: StepState;
  detail?: string;
}

export interface Health {
  ok: boolean;
  agvs_known?: number;
}

/** How long the splash waits for the backend before going on to the login screen (which explains the problem). */
export const BACKEND_WAIT_MS = 4000;
const POLL_MS = 250;
/** AGV discovery is done when the count is stable for this long (or the wait ends). */
const DISCOVERY_STABLE_MS = 600;
const DISCOVERY_MAX_MS = 1800;

export function initialSteps(signedIn: boolean): BootStep[] {
  return [
    { id: "services", label: "Starting services", state: "active" },
    { id: "network", label: "Connecting to fleet network", state: "pending" },
    { id: "discover", label: "Discovering AGVs", state: "pending" },
    { id: "maps", label: signedIn ? "Loading maps" : "Loading interface", state: "pending" },
  ];
}

async function health(signal: AbortSignal): Promise<Health | null> {
  try {
    const r = await fetch(`${apiBase()}/api/v1/health`, { signal });
    return r.ok ? ((await r.json()) as Health) : null;
  } catch {
    return null;
  }
}

const sleep = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve) => {
    const t = setTimeout(resolve, ms);
    signal.addEventListener("abort", () => {
      clearTimeout(t);
      resolve();
    });
  });

/** Runs the startup checks, reporting each step. Resolves when everything that can be done is done. */
export async function runBoot(update: (id: BootStep["id"], patch: Partial<BootStep>) => void, signal: AbortSignal): Promise<void> {
  const t0 = performance.now();
  const aborted = () => signal.aborted;
  // 1. Backend service (also proves its fleet link is up: the backend opens Zenoh before serving).
  let h: Health | null = null;
  while (!aborted() && performance.now() - t0 < BACKEND_WAIT_MS) {
    h = await health(signal);
    if (h?.ok) break;
    await sleep(POLL_MS, signal);
  }
  if (aborted()) return;
  if (!h?.ok) {
    update("services", { state: "warn", detail: "Backend not reachable" });
    update("network", { state: "warn", detail: "Skipped" });
    update("discover", { state: "warn", detail: "Skipped" });
  } else {
    update("services", { state: "done" });
    update("network", { state: "active" });
    // 2. Fleet network: the backend reports the AGVs it can hear; one more poll confirms the link is steady.
    const h2 = await health(signal);
    update("network", { state: "done", detail: h2?.ok ? undefined : "Unstable" });
    // 3. Discovery: wait until the number of AGVs heard is stable.
    update("discover", { state: "active" });
    const d0 = performance.now();
    let count = h2?.agvs_known ?? h.agvs_known ?? 0;
    let stableSince = performance.now();
    update("discover", { label: `Discovering AGVs (${count} found)` });
    while (!aborted() && performance.now() - d0 < DISCOVERY_MAX_MS && performance.now() - stableSince < DISCOVERY_STABLE_MS) {
      await sleep(POLL_MS, signal);
      const n = (await health(signal))?.agvs_known ?? count;
      if (n !== count) {
        count = n;
        stableSince = performance.now();
        update("discover", { label: `Discovering AGVs (${count} found)` });
      }
    }
    update("discover", { state: count > 0 ? "done" : "warn", label: `Discovering AGVs (${count} found)` });
  }
  if (aborted()) return;
  // 4. Maps (signed in: the map list and the active map image are fetched into the HTTP cache) or the interface.
  update("maps", { state: "active" });
  const token = useAuth.getState().token;
  try {
    if (token && h?.ok) {
      const headers = { Authorization: `Bearer ${token}` };
      const r = await fetch(`${apiBase()}/api/v1/maps`, { headers, signal });
      const maps = r.ok ? ((await r.json()) as { map_id: string }[]) : [];
      await Promise.all(maps.slice(0, 2).map((m) => fetch(`${apiBase()}/api/v1/maps/${encodeURIComponent(m.map_id)}/image`, { headers, signal }).catch(() => null)));
      update("maps", { state: "done", detail: `${maps.length} map${maps.length === 1 ? "" : "s"}` });
    } else {
      await Promise.all([document.fonts.ready, import("../screens/FleetOverview")]);
      update("maps", { state: "done" });
    }
  } catch {
    update("maps", { state: aborted() ? "done" : "warn" });
  }
}
