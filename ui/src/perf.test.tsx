// P4.4 render budget: 10 AGVs at 10 Hz. The backend sends each AGV's status as its own WebSocket frame (100 frames/s);
// the Fleet screen must not re-render per frame, and a status of one AGV must only re-render that AGV's card.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render } from "@testing-library/react";
import { Profiler, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useAuth } from "./api/auth";
import { TelemetrySocket, useTelemetry, FLUSH_MS } from "./api/telemetry";
import type { TelemetryMessage } from "./api/types";

const badgeRenders = vi.hoisted(() => ({ count: 0 }));
vi.mock("./map/FleetMap", () => ({ FleetMap: () => <div data-testid="map" /> }));
vi.mock("./components/StatusBadge", () => ({
  StatusBadge: ({ look }: { look: { label: string } }) => {
    badgeRenders.count += 1;
    return <span>{look.label}</span>;
  },
}));

const { FleetOverview } = await import("./screens/FleetOverview");
const { TopBar } = await import("./components/TopBar");

class FakeSocket {
  static last: FakeSocket | null = null;
  static readonly OPEN = 1;
  readyState = 1;
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  constructor() {
    FakeSocket.last = this;
  }
  send(): void {}
  close(): void {}
}

const AGVS = 10;
const status = (id: number, x: number): TelemetryMessage => ({
  type: "status",
  agv_id: id,
  stale: false,
  status: { agv_id: id, state: "RUNNING_MISSION", pose: { x, y: id, theta: 0 }, battery: { pct: 80, voltage_v: 15, current_a: 1, charging: false } },
});

function wrap(children: ReactNode) {
  return <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>;
}

describe("render budget with 10 AGVs at 10 Hz", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal("WebSocket", FakeSocket);
    useAuth.setState({ token: "t", user: { username: "olga", role: "operator" } } as never);
    useTelemetry.getState().reset();
    badgeRenders.count = 0;
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("re-renders the Fleet screen once per burst and only the cards that changed", () => {
    const socket = new TelemetrySocket("t");
    socket.start();
    const ws = FakeSocket.last;
    if (!ws) throw new Error("no socket");
    const step = (fn: () => unknown) => {
      act(() => {
        fn();
      });
    };
    const deliver = (msg: TelemetryMessage) => step(() => ws.onmessage?.({ data: JSON.stringify(msg) }));
    for (let id = 1; id <= AGVS; id++) deliver(status(id, 0));
    step(() => vi.advanceTimersByTime(FLUSH_MS));

    let commits = 0;
    render(
      wrap(
        <Profiler id="fleet" onRender={() => (commits += 1)}>
          <TopBar />
          <FleetOverview />
        </Profiler>,
      ),
    );
    commits = 0;
    badgeRenders.count = 0;
    // One second of telemetry: 10 bursts, each one frame per AGV (separate tasks, as from a real WebSocket).
    for (let tick = 1; tick <= 10; tick++) {
      for (let id = 1; id <= AGVS; id++) deliver(status(id, tick * 0.05));
      step(() => vi.advanceTimersByTime(FLUSH_MS));
    }
    console.info(`perf: ${commits} commits, ${badgeRenders.count} card badge renders for 100 status frames`);
    expect(commits).toBeLessThanOrEqual(12); // one per burst (+ slack), not one per frame (100)
    expect(badgeRenders.count).toBeLessThanOrEqual(10 * AGVS + 10); // each card once per burst at most
    expect(Object.keys(useTelemetry.getState().agvs)).toHaveLength(AGVS);
    expect(useTelemetry.getState().agvs[7]?.status?.pose?.x).toBeCloseTo(0.5);

    // Only AGV-03 reports: only its card re-renders.
    badgeRenders.count = 0;
    deliver(status(3, 9));
    step(() => vi.advanceTimersByTime(FLUSH_MS));
    expect(badgeRenders.count).toBeLessThanOrEqual(1);
    socket.stop();
  });
});
