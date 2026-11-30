// Missions screen: open a mission, edit steps, save, publish, start it on an AGV; start is only offered where the
// mission is stored; operators can run but not edit.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAuth } from "../api/auth";
import { useTelemetry } from "../api/telemetry";

const calls: { path: string; method: string; body: unknown }[] = [];
const MISSION = {
  format: "fcs.mission",
  format_version: 1,
  mission_id: "loop_a",
  version: 2,
  name: "Loop A",
  route_graph_id: "hall",
  steps: [{ type: "go_to", target: "S1" }, { type: "wait_s", value: 5 }, { type: "loop", value: 0 }],
  rules: [],
};
const GRAPH = { graph_id: "hall", version: 1, map_id: "m", nodes: [{ id: "S1", x: 0, y: 0, type: "station" }, { id: "S2", x: 5, y: 0, type: "station" }], lanes: [] };

vi.mock("../api/client", async (orig) => {
  const real = await orig<typeof import("../api/client")>();
  return {
    ...real,
    api: vi.fn((path: string, opts: { method?: string; body?: unknown } = {}) => {
      calls.push({ path, method: opts.method ?? "GET", body: opts.body });
      if (path === "/missions") return Promise.resolve([{ doc_id: "loop_a", version: 2, ref_id: "hall", checksum: "c", created_at: 0, created_by: "eng" }]);
      if (path === "/missions/loop_a" && (opts.method ?? "GET") === "GET") return Promise.resolve(MISSION);
      if (path === "/missions/loop_a" && opts.method === "PUT")
        return Promise.resolve({ doc_id: "loop_a", version: 3, checksum: "x", validation: { ok: true, errors: [], warnings: [] }, doc: MISSION });
      if (path === "/missions/loop_a/publish") return Promise.resolve({ kind: "mission", doc_id: "loop_a", version: 3, results: { "1": { ok: true, message: "" } } });
      if (path === "/route-graphs") return Promise.resolve([{ doc_id: "hall", version: 1, ref_id: "m", checksum: "c", created_at: 0, created_by: "eng" }]);
      if (path === "/route-graphs/hall") return Promise.resolve(GRAPH);
      if (path === "/agvs/1/config/mission") return Promise.resolve([{ doc_id: "loop_a", version: 2, checksum: "c", active: false }]);
      if (path === "/agvs/2/config/mission") return Promise.resolve([]);
      if (path.endsWith("/commands")) return Promise.resolve({ agv_id: 1, request_id: "r", ok: true, message: "ok", data: {} });
      return Promise.resolve([]);
    }),
  };
});

const { Missions } = await import("./Missions");

function seed(): void {
  useTelemetry.getState().reset();
  useTelemetry.getState().applyMany(
    [1, 2].map((id) => ({
      type: "status" as const,
      agv_id: id,
      stale: false,
      status: { agv_id: id, state: "IDLE" as const, pose: { x: 0, y: 0, theta: 0 }, mission: { state: "none" as const } },
    })),
  );
}

async function settle(): Promise<void> {
  await act(async () => {
    await new Promise((r) => setTimeout(r, 30));
  });
}

function renderScreen() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Missions />
    </QueryClientProvider>,
  );
}

describe("Missions screen", () => {
  beforeEach(() => {
    calls.length = 0;
    seed();
  });

  it("edits, saves, publishes and starts a mission as an engineer", async () => {
    useAuth.setState({ token: "t", user: { id: 1, username: "erik", role: "engineer", active: true } } as never);
    const user = userEvent.setup();
    renderScreen();
    await settle();
    await user.click(await screen.findByRole("button", { name: /loop_a/ }));
    await settle();
    expect(screen.getAllByTestId("mission-step")).toHaveLength(3);

    await user.click(screen.getByRole("button", { name: "Move step 2 up" }));
    expect(within(screen.getAllByTestId("mission-step")[0] as HTMLElement).getByLabelText("Step 1 type")).toHaveValue("wait_s");
    await user.click(screen.getByRole("button", { name: /Save version/ }));
    await settle();
    const put = calls.find((c) => c.method === "PUT");
    expect((put?.body as { base_version: number; doc: { steps: { type: string }[] } }).base_version).toBe(2);
    expect((put?.body as { doc: { steps: { type: string }[] } }).doc.steps.map((s) => s.type)).toEqual(["wait_s", "go_to", "loop"]);

    const run1 = screen.getByTestId("run-1");
    expect(within(run1).getByText(/loop_a on this AGV: v2 \(older than the PC\)/)).toBeInTheDocument();
    expect(within(screen.getByTestId("run-2")).getByRole("button", { name: /Start loop_a/ })).toBeDisabled(); // not stored there
    await user.click(within(run1).getByRole("checkbox", { name: "Publish to AGV-01" }));
    await user.click(screen.getByRole("button", { name: /Publish v3 to 1 AGV/ }));
    await settle();
    expect(calls.some((c) => c.path === "/missions/loop_a/publish" && JSON.stringify(c.body) === JSON.stringify({ agv_ids: [1] }))).toBe(true);

    // Fresh telemetry: under a busy parallel run the seeded status can be older than stale_after_s (1 s) by now,
    // and Start is (correctly) disabled for stale AGVs.
    act(() => seed());
    // Wait until the publish refetch has enabled Start (slower when the whole suite runs in parallel).
    await waitFor(() => expect(within(run1).getByRole("button", { name: /Start loop_a/ })).toBeEnabled(), { timeout: 4000 });
    await user.click(within(run1).getByRole("button", { name: /Start loop_a/ }));
    await waitFor(() => expect(calls.find((c) => c.path === "/agvs/1/commands")?.body).toEqual({ command: "start_mission", params: { mission_id: "loop_a" } }), { timeout: 4000 });
  });

  it("lets an operator run missions but not edit them", async () => {
    useAuth.setState({ token: "t", user: { id: 2, username: "olga", role: "operator", active: true } } as never);
    const user = userEvent.setup();
    renderScreen();
    await settle();
    expect(screen.queryByLabelText("New mission id")).toBeNull();
    await user.click(await screen.findByRole("button", { name: /loop_a/ }));
    await settle();
    expect(screen.getByRole("button", { name: /Save version/ })).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Publish/ })).toBeNull();
    expect(within(screen.getByTestId("run-1")).getByRole("button", { name: /Start loop_a/ })).toBeEnabled();
  });

  it("keeps every step when steps are added in quick succession", async () => {
    useAuth.setState({ token: "t", user: { id: 1, username: "erik", role: "engineer", active: true } } as never);
    renderScreen();
    await settle();
    fireEvent.change(screen.getByLabelText("New mission id"), { target: { value: "quick" } });
    fireEvent.click(screen.getByRole("button", { name: "Create mission" }));
    act(() => {
      for (const label of ["Wait", "Go to", "Loop"]) fireEvent.click(screen.getByRole("button", { name: `Add step: ${label}` }));
    });
    expect(screen.getAllByTestId("mission-step")).toHaveLength(4);
  });
});
