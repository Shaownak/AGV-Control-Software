// Recovery actions in the AGV side panel: Clear faults / Home steering appear for a faulted AGV and need an engineer.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAuth } from "../api/auth";
import { useTelemetry } from "../api/telemetry";
import { useUi } from "../store";

const sent = vi.hoisted(() => [] as unknown[]);
vi.mock("../api/queries", async (orig) => ({
  ...(await orig<typeof import("../api/queries")>()),
  // The panel looks up the nearest charger in the route graph ("Go to charger"); no graph here.
  useRouteGraphForMap: () => ({ data: undefined }),
  sendCommand: vi.fn((args: unknown) => {
    sent.push(args);
    return Promise.resolve({ ok: true, message: "ok" });
  }),
}));

const { ContextPanel } = await import("./ContextPanel");

function seed(state: "FAULT" | "IDLE"): void {
  useTelemetry.getState().reset();
  useTelemetry.getState().applyMany([{ type: "status", agv_id: 4, stale: false, status: { agv_id: 4, state, pose: { x: 0, y: 0, theta: 0 } } }]);
  useUi.setState({ selected: 4 });
}

function renderPanel() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ContextPanel />
    </QueryClientProvider>,
  );
}

describe("ContextPanel recovery", () => {
  beforeEach(() => {
    sent.length = 0;
    // The speed slider (Radix) measures itself; jsdom has no ResizeObserver.
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe(): void {}
        unobserve(): void {}
        disconnect(): void {}
      },
    );
  });

  it("offers Clear faults to an engineer for a faulted AGV", async () => {
    useAuth.setState({ token: "t", user: { id: 1, username: "erik", role: "engineer", active: true } } as never);
    seed("FAULT");
    renderPanel();
    const box = screen.getByTestId("recovery");
    await userEvent.setup().click(within(box).getByRole("button", { name: /Clear faults/ }));
    expect(sent).toEqual([{ agvId: 4, command: "clear_faults", params: {} }]);
    expect(within(box).getByRole("button", { name: /Home steering/ })).toBeEnabled();
  });

  it("disables it for operators and hides it for a healthy AGV", () => {
    useAuth.setState({ token: "t", user: { id: 2, username: "olga", role: "operator", active: true } } as never);
    seed("FAULT");
    renderPanel();
    expect(within(screen.getByTestId("recovery")).getByRole("button", { name: /Clear faults/ })).toBeDisabled();
  });

  it("shows no recovery box while the AGV is fine", () => {
    useAuth.setState({ token: "t", user: { id: 1, username: "erik", role: "engineer", active: true } } as never);
    seed("IDLE");
    renderPanel();
    expect(screen.queryByTestId("recovery")).toBeNull();
  });
});
