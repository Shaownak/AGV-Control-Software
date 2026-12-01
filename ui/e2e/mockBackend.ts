// Deterministic mock of the FCS backend for Playwright: REST /api/v1 and the /ws/telemetry WebSocket, with 10 AGVs
// in fixed states (running, charging, E-stop, fault, offline, ...). Records POSTs so tests can assert commands.
import { readFileSync } from "node:fs";

import type { Page, Request } from "@playwright/test";

const fx = (name: string) => new URL(`./fixtures/${name}`, import.meta.url);
const GRAPH = JSON.parse(readFileSync(fx("graph.json"), "utf8")) as unknown;
const MAP_META = JSON.parse(readFileSync(fx("map_meta.json"), "utf8")) as { map_id: string };
const MAP_PNG = readFileSync(fx("map.png"));
const MISSIONS = JSON.parse(readFileSync(fx("missions.json"), "utf8")) as { mission_id: string }[];
const POSES = JSON.parse(readFileSync(fx("poses.json"), "utf8")) as [number, number, number][];
const NOW_S = 1_800_000_000;

const STATES = ["RUNNING_MISSION", "CHARGING", "ESTOP", "RUNNING_MISSION", "FAULT", "IDLE", "RUNNING_MISSION", "OFFLINE", "PAUSED", "RUNNING_MISSION"] as const;

export const USER = { id: 1, username: "admin", role: "admin", active: true, created_at: NOW_S };

function agvView(i: number) {
  const id = i + 1;
  const [x, y, theta] = POSES[i] ?? [5, 5, 0];
  const state = STATES[i] ?? "IDLE";
  const online = state !== "OFFLINE";
  const running = state === "RUNNING_MISSION";
  return {
    agv_id: id,
    name: `AGV-${String(id).padStart(2, "0")}`,
    online,
    stale: false,
    status_age_s: 0,
    info: { agv_id: id, name: `AGV-${String(id).padStart(2, "0")}`, model: "FCS-600", sw_version: "1.4.0", fw_version: "0.9.2", cameras: ["front", "rear"], simulated: true },
    status: online
      ? {
          agv_id: id,
          state,
          pose: { x, y, theta },
          velocity: { vx: running ? 0.42 : 0, vy: 0, wz: 0 },
          battery: { pct: [87, 34, 76, 92, 64, 58, 81, 0, 47, 15][i] ?? 70, voltage_v: 15.4, current_a: 2.1, charging: state === "CHARGING" },
          motion_enabled: running,
          estop_latched: state === "ESTOP",
          speed_limit_m_s: 0.5,
          map_id: MAP_META.map_id,
          route_graph_version: 1,
          mission: running || state === "PAUSED" ? { mission_id: `demo_loop_${id}`, step: id % 4, step_count: 5, state: running ? "running" : "paused" } : { state: "none" },
          current_lane: running ? `R${String(id).padStart(2, "0")}` : "",
          current_node: "",
          localization_score: 0.95,
          link: { type: id === 6 ? "wired" : "wifi", rssi_dbm: -50 - id * 3, ip: `10.0.0.${id}` },
          steering_rad: [0.1 * (id % 3), 0.1 * (id % 3)],
        }
      : null,
    active_alarms: [],
  };
}

const ALARMS = [
  { id: 1, agv_id: 3, code: "ESTOP-A", severity: "critical", message: "E-stop A pressed", suggested_fix: "Release E-stop A (twist to unlock).", raised_at: NOW_S, cleared_at: null, active: true, acked_by: null, acked_at: null },
  { id: 2, agv_id: 5, code: "MOTOR-FAULT", severity: "error", message: "Hub motor fault", suggested_fix: "Check the RS485 wiring.", raised_at: NOW_S - 30, cleared_at: null, active: true, acked_by: null, acked_at: null },
  { id: 3, agv_id: 10, code: "BATTERY-LOW", severity: "warning", message: "Battery low", suggested_fix: "Send it to a charger.", raised_at: NOW_S - 60, cleared_at: null, active: true, acked_by: "admin", acked_at: NOW_S },
];

export interface MockOptions {
  /** Include the unacknowledged critical alarm (banner + sound). Default true. */
  critical?: boolean;
  /** No floor map on the PC (synthetic factory view). */
  noMap?: boolean;
}

export interface Mock {
  posts: { path: string; body: unknown }[];
  stopAll: () => number;
}

function json(body: unknown, status = 200) {
  return { status, contentType: "application/json", body: JSON.stringify(body) };
}

export async function mockBackend(page: Page, opts: MockOptions = {}): Promise<Mock> {
  const posts: Mock["posts"] = [];
  const alarms = opts.critical === false ? ALARMS.slice(1) : ALARMS;
  const agvs = Array.from({ length: 10 }, (_, i) => agvView(i));

  await page.route("http://127.0.0.1:8470/api/v1/**", async (route, request: Request) => {
    const url = new URL(request.url());
    const path = url.pathname.replace("/api/v1", "");
    const method = request.method();
    if (method !== "GET") {
      let body: unknown;
      try {
        body = request.postDataJSON();
      } catch {
        body = request.postData();
      }
      posts.push({ path, body });
      if (path === "/fleet/stop-all") return route.fulfill(json({ broadcast: true, results: {} }));
      if (path === "/auth/login") return route.fulfill(json({ access_token: "e2e-token", token_type: "bearer", user: USER }));
      if (path.endsWith("/commands")) return route.fulfill(json({ agv_id: 1, request_id: "r", ok: true, message: "ok", data: {} }));
      if (path.endsWith("/video")) return route.fulfill(json({ agv_id: 1, request_id: "r", ok: false, message: "no video in the e2e mock", whep_url: "" }));
      return route.fulfill(json({ ok: true }));
    }
    if (path === "/health") return route.fulfill(json({ ok: true, version: "0.1.0", agvs_known: 10, ws_clients: 1 }));
    if (path === "/agvs") return route.fulfill(json(agvs));
    if (path === "/alarms") return route.fulfill(json(alarms));
    if (opts.noMap && path.startsWith("/maps")) return route.fulfill(path === "/maps" ? json([]) : json({ detail: "not found" }, 404));
    if (path === "/maps") return route.fulfill(json([MAP_META]));
    if (path === `/maps/${MAP_META.map_id}`) return route.fulfill(json(MAP_META));
    if (path === `/maps/${MAP_META.map_id}/image`) return route.fulfill({ status: 200, contentType: "image/png", body: MAP_PNG });
    if (path === "/route-graphs") return route.fulfill(json([{ doc_id: "demo_hall", version: 1, ref_id: MAP_META.map_id, checksum: "c", created_at: NOW_S, created_by: "admin" }]));
    if (path.startsWith("/route-graphs/demo_hall/versions")) return route.fulfill(json([{ doc_id: "demo_hall", version: 1, ref_id: MAP_META.map_id, checksum: "c", created_at: NOW_S, created_by: "admin" }]));
    if (path.startsWith("/route-graphs/demo_hall")) return route.fulfill(json(GRAPH));
    if (path === "/missions") return route.fulfill(json(MISSIONS.map((m) => ({ doc_id: m.mission_id, version: 1, ref_id: "demo_hall", checksum: "c", created_at: NOW_S, created_by: "admin" }))));
    const mission = MISSIONS.find((m) => path === `/missions/${m.mission_id}`);
    if (mission) return route.fulfill(json(mission));
    if (path === "/fleet/roster") return route.fulfill(json({ roster: { roster_version: 1, agv_ids: agvs.map((a) => a.agv_id), out_of_service: [] }, agv_versions: {} }));
    if (path === "/fleet/detection-rules") return route.fulfill(json({ detection_rules: { version: 1, rules: [] }, agv_versions: {} }));
    if (path === "/users") return route.fulfill(json([USER, { id: 2, username: "olga", role: "operator", active: true, created_at: NOW_S }]));
    if (path === "/faults") return route.fulfill(json([]));
    if (path === "/params/catalog") return route.fulfill(json([]));
    if (/^\/agvs\/\d+\/diagnostics$/.test(path)) {
      return route.fulfill(
        json({
          agv_id: 1,
          online: true,
          health: {
            agv_id: 1,
            cpu_pct: 24,
            cpu_temp_c: 52,
            mem_pct: 38,
            disk_pct: 41,
            uptime_s: 3600,
            checks: [
              { name: "arduino_link", level: "ok", message: "ok" },
              { name: "lidar", level: "ok", message: "ok" },
              { name: "hub_motors", level: "warn", message: "temperature high", value: 61 },
              { name: "battery", level: "ok", message: "64%" },
            ],
          },
          health_age_s: 1,
          fault_bits: 0,
          faults: [],
          alarms: [],
        }),
      );
    }
    if (/^\/agvs\/\d+\/params\/versions/.test(path)) return route.fulfill(json([]));
    if (/^\/agvs\/\d+\/params$/.test(path)) return route.fulfill(json({ params: null, agv_version: null }));
    if (/^\/agvs\/\d+\/config\//.test(path)) return route.fulfill(json([{ doc_id: "demo_loop_1", version: 1, checksum: "c", active: false }]));
    if (path.startsWith("/logs/")) return route.fulfill(json({ agv_id: 1, since: 0, records: [{ stamp: NOW_S, level: "info", logger: "agent", message: "mission demo_loop_1 step 2/5" }], truncated: false }));
    if (path.startsWith("/events")) return route.fulfill(json([]));
    if (path.startsWith("/journal/sync")) return route.fulfill(json(agvs.map((a) => ({ agv_id: a.agv_id, online: a.online, journal_id: "j", last_seq: 5, newest_seq: 5, behind: 0, synced_at: NOW_S, lost_records: 0 }))));
    if (path.startsWith("/replay")) return route.fulfill(json({ since: NOW_S - 600, until: NOW_S, agvs: [], events: [] }));
    return route.fulfill(json([]));
  });

  await page.routeWebSocket(/\/ws\/telemetry/, (ws) => {
    ws.send(
      JSON.stringify({
        type: "snapshot",
        agvs: agvs.map((a) => ({ ...a, active_alarms: alarms.filter((x) => x.agv_id === a.agv_id && !x.acked_by).map((x) => ({ agv_id: x.agv_id, code: x.code, severity: x.severity, message: x.message, active: true })) })),
        config: { telemetry_hz: 10, stale_after_s: 3600, offline_timeout_s: 7200, user: "admin", role: "admin" },
      }),
    );
    ws.onMessage(() => undefined);
  });
  await page.routeWebSocket(/\/ws\/teleop/, (ws) => ws.onMessage(() => undefined));

  return { posts, stopAll: () => posts.filter((p) => p.path === "/fleet/stop-all").length };
}

/** Signed-in session, theme, reduced motion and no splash, before the app loads. */
export async function prepare(page: Page, theme: "dark" | "light", screen = "fleet"): Promise<void> {
  await page.addInitScript(
    ([t, s, user]) => {
      sessionStorage.setItem("fcs-auth", JSON.stringify({ state: { token: "e2e-token", user }, version: 0 }));
      localStorage.setItem("fcs-ui", JSON.stringify({ state: { theme: t, screen: s, showPaths: true, showScan: false, showDetections: true, drawerOpen: true }, version: 0 }));
      localStorage.setItem("fcs-prefs", JSON.stringify({ state: { accent: "graphite", reduceMotion: true, quality: "performance", detectedQuality: "performance", railExpanded: false, fleetView: "2d", sound: { master: 0, volume: { interface: 0, notifications: 0, alarms: 0.35 }, muted: { interface: true, notifications: true } } }, version: 1 }));
    },
    [theme, screen, USER] as const,
  );
}
