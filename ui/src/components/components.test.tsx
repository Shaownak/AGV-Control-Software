import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useAuth } from "../api/auth";
import type { AgvLive } from "../api/telemetry";
import { AgvCard } from "./AgvCard";
import { StopAllButton } from "./StopAllButton";

const agv = (over: Partial<AgvLive> = {}): AgvLive => ({
  agv_id: 3,
  name: "AGV-03",
  online: true,
  info: null,
  rx: 1000,
  status: {
    agv_id: 3,
    state: "RUNNING_MISSION",
    battery: { pct: 15, voltage_v: 14, current_a: 1, charging: false },
    link: { type: "wifi", rssi_dbm: -61, ip: "" },
    mission: { mission_id: "loop_a", step: 1, step_count: 5, state: "running" },
  },
  ...over,
});

describe("AgvCard", () => {
  it("shows name, status with icon, battery, link and mission", () => {
    render(<AgvCard agv={agv()} stale={false} now={1000} selected={false} onSelect={() => undefined} />);
    expect(screen.getByText("AGV-03")).toBeInTheDocument();
    expect(screen.getByText("Running").closest("[data-tone]")).toHaveAttribute("data-tone", "running");
    expect(screen.getByText("15 %")).toBeInTheDocument();
    expect(screen.getByText(/wifi -61 dBm/)).toBeInTheDocument();
    expect(screen.getByText(/Mission loop_a · step 2\/5/)).toBeInTheDocument();
  });

  it("makes stale and offline data obvious", () => {
    const { rerender } = render(<AgvCard agv={agv()} stale={true} now={6000} selected={false} onSelect={() => undefined} />);
    expect(screen.getByText("Running (stale)")).toBeInTheDocument();
    expect(screen.getByText(/Last data 5 s ago/)).toBeInTheDocument();
    rerender(<AgvCard agv={agv({ online: false })} stale={true} now={6000} selected={false} onSelect={() => undefined} />);
    expect(screen.getAllByText("Offline").length).toBeGreaterThan(0);
  });
});

describe("StopAllButton", () => {
  beforeEach(() => {
    useAuth.setState({ token: "tok", user: { id: 1, username: "olga", role: "operator", active: true, created_at: 0 } });
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("posts to /fleet/stop-all immediately (no confirmation) with the token", async () => {
    const fetchMock = vi.fn(() => Promise.resolve(new Response(JSON.stringify({ broadcast: true, results: {} }), { status: 200 })));
    vi.stubGlobal("fetch", fetchMock);
    render(<StopAllButton />);
    await userEvent.click(screen.getByRole("button", { name: "Stop all AGVs" }));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toMatch(/\/api\/v1\/fleet\/stop-all$/);
    expect(init.method).toBe("POST");
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer tok");
  });
});

describe("CameraPanel", () => {
  it("says when an AGV has no cameras", async () => {
    const { CameraPanel } = await import("./CameraPanel");
    render(<CameraPanel agvId={1} cameras={[]} online={true} />);
    expect(screen.getByText(/no cameras reported/i)).toBeInTheDocument();
  });

  it("offers one button per camera and is disabled while offline", async () => {
    const { CameraPanel } = await import("./CameraPanel");
    render(<CameraPanel agvId={1} cameras={["front", "rear"]} online={false} />);
    expect(screen.getByRole("button", { name: /front/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: /rear/ })).toBeDisabled();
    expect(screen.getByText(/AGV offline/)).toBeInTheDocument();
  });
});
