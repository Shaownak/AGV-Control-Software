// P4.4 accessibility: axe-core on every screen and the shell (names for controls and fields, valid ARIA, landmarks,
// list structure, ...). Colour contrast is checked separately (jsdom cannot compute colours): see index.css and
// docs in ui/README.md. The map canvas is mocked.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render } from "@testing-library/react";
import axe from "axe-core";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAuth } from "./api/auth";
import { useTelemetry } from "./api/telemetry";
import type { TelemetryMessage } from "./api/types";

vi.mock("./map/FleetMap", () => ({ FleetMap: () => <div role="img" aria-label="Fleet map" /> }));

const NOW_S = 1_800_000_000;
const responses: Record<string, unknown> = {
  "/alarms": [{ id: 1, agv_id: 1, code: "BUMPER", severity: "error", message: "Bumper hit", suggested_fix: "Free it", raised_at: NOW_S, cleared_at: null, active: true, acked_by: null, acked_at: null }],
  "/maps": [{ map_id: "hall", version: 2, name: "Hall", resolution_m: 0.05, origin: { x: 0, y: 0 }, width: 600, height: 400, size_m: [30, 20], checksum: "c", created_at: NOW_S, created_by: "admin" }],
  "/route-graphs": [{ doc_id: "hall", version: 1, ref_id: "hall", checksum: "c", created_at: NOW_S, created_by: "eng" }],
  "/missions": [{ doc_id: "loop_a", version: 2, ref_id: "hall", checksum: "c", created_at: NOW_S, created_by: "eng" }],
  "/fleet/roster": { roster: { roster_version: 1, agv_ids: [1, 2], out_of_service: [] } },
  "/fleet/detection-rules": { detection_rules: { version: 1, rules: [] } },
  "/users": [{ id: 1, username: "admin", role: "admin", active: true }],
  "/faults": [],
  "/params/catalog": [],
  "/journal/sync": [{ agv_id: 1, online: true, journal_id: "j", last_seq: 5, newest_seq: 5, behind: 0, synced_at: NOW_S, lost_records: 0 }],
};
vi.mock("./api/client", async (orig) => {
  const real = await orig<typeof import("./api/client")>();
  return {
    ...real,
    api: vi.fn((path: string) => {
      const key = Object.keys(responses).find((k) => path === k || path.startsWith(`${k}?`));
      if (key) return Promise.resolve(responses[key]);
      if (path.startsWith("/agvs/") && path.endsWith("/diagnostics"))
        return Promise.resolve({ agv_id: 1, online: true, health: null, health_age_s: null, fault_bits: 0, faults: [], alarms: [] });
      if (path.startsWith("/agvs/") && path.includes("/params/versions")) return Promise.resolve([]);
      if (path.startsWith("/agvs/") && path.endsWith("/params")) return Promise.resolve({ params: null, agv_version: null });
      if (path.startsWith("/logs/")) return Promise.resolve({ agv_id: 1, since: 0, records: [], truncated: false });
      if (path.startsWith("/events")) return Promise.resolve([]);
      return Promise.resolve([]);
    }),
  };
});

const { FleetOverview } = await import("./screens/FleetOverview");
const { Diagnostics } = await import("./screens/Diagnostics");
const { MapStudio } = await import("./screens/MapStudio");
const { Settings } = await import("./screens/Settings");
const { Tuning } = await import("./screens/Tuning");
const { Replay } = await import("./screens/Replay");
const { ManualDrive } = await import("./screens/ManualDrive");
const { Login } = await import("./screens/Login");
const { Missions } = await import("./screens/Missions");
const { TopBar } = await import("./components/TopBar");
const { NavRail } = await import("./components/NavRail");
const { ConnectionBanner } = await import("./components/ConnectionBanner");

function seed(): void {
  useTelemetry.getState().reset();
  const msgs: TelemetryMessage[] = [1, 2].map((id) => ({
    type: "status",
    agv_id: id,
    stale: false,
    status: { agv_id: id, state: id === 1 ? "RUNNING_MISSION" : "IDLE", pose: { x: id, y: 1, theta: 0 }, battery: { pct: 70, voltage_v: 15, current_a: 1, charging: false }, map_id: "hall" },
  }));
  useTelemetry.getState().applyMany(msgs);
}

async function violations(ui: ReactNode): Promise<string[]> {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const { container } = render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
  await act(async () => {
    await new Promise((r) => setTimeout(r, 30)); // let queries resolve
  });
  const result = await axe.run(container, { rules: { "color-contrast": { enabled: false }, region: { enabled: false } } });
  return result.violations.map((v) => `${v.id}: ${v.help} -> ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(", ")}`);
}

class NoResizeObserver {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

describe("accessibility (axe)", () => {
  beforeEach(() => {
    vi.stubGlobal("ResizeObserver", NoResizeObserver);
    // axe probes a canvas (icon ligatures); jsdom has none and would print "Not implemented" to stderr.
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
    useAuth.setState({ token: "t", user: { id: 1, username: "admin", role: "admin", active: true } } as never);
    seed();
  });

  const cases: [string, () => ReactNode][] = [
    ["login", () => <Login />],
    ["top bar + nav + banner", () => (
      <>
        <TopBar />
        <ConnectionBanner />
        <NavRail />
      </>
    )],
    ["fleet overview", () => <FleetOverview />],
    ["manual drive", () => <ManualDrive />],
    ["map studio", () => <MapStudio />],
    ["missions", () => <Missions />],
    ["diagnostics", () => <Diagnostics />],
    ["tuning", () => <Tuning />],
    ["replay", () => <Replay />],
    ["settings", () => <Settings />],
  ];
  it.each(cases)("%s has no violations", async (_name, ui) => {
    expect(await violations(ui())).toEqual([]);
  });
});
