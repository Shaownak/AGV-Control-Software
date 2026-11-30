import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { useTelemetry } from "../api/telemetry";
import type { TelemetryMessage } from "../api/types";
import { ALARM_MIN_VOLUME, effectiveQuality, usePrefs } from "../prefs";
import { sfx, sound } from "../sound/engine";
import { useUi } from "../store";
import { CommandPalette, score } from "./CommandPalette";
import { estopAgvs } from "./SafetyBanners";
import { initialSteps } from "./bootSteps";

function seed(states: Record<number, "IDLE" | "ESTOP" | "RUNNING_MISSION">) {
  useTelemetry.getState().reset();
  const msgs: TelemetryMessage[] = Object.entries(states).map(([id, state]) => ({
    type: "status",
    agv_id: Number(id),
    stale: false,
    status: { agv_id: Number(id), state },
  }));
  useTelemetry.getState().applyMany(msgs);
}

describe("command palette", () => {
  beforeEach(() => useUi.setState({ paletteOpen: false, screen: "fleet", selected: null }));

  it("scores substring matches above scattered ones and rejects non-matches", () => {
    expect(score("map", "Map Studio")).toBeGreaterThan(score("map", "Manual drive pause"));
    expect(score("zz", "Fleet")).toBe(0);
    expect(score("", "anything")).toBe(1);
  });

  it("opens with Ctrl+K, finds an AGV and opens its detail on Enter", () => {
    seed({ 1: "IDLE", 7: "RUNNING_MISSION" });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <CommandPalette />
      </QueryClientProvider>,
    );
    act(() => {
      fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    });
    const input = screen.getByRole("combobox", { name: "Search" });
    fireEvent.change(input, { target: { value: "AGV-07" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(useUi.getState().selected).toBe(7);
    expect(useUi.getState().screen).toBe("agv");
    expect(useUi.getState().paletteOpen).toBe(false);
  });
});

describe("safety banners", () => {
  it("lists every online AGV with a latched E-stop", () => {
    seed({ 1: "IDLE", 3: "ESTOP", 5: "ESTOP" });
    expect(estopAgvs(useTelemetry.getState().agvs).map((a) => a.id)).toEqual([3, 5]);
  });
});

describe("preferences and sound", () => {
  it("never lets the alarm volume go below the floor", () => {
    usePrefs.getState().setVolume("alarms", 0);
    expect(usePrefs.getState().sound.volume.alarms).toBe(ALARM_MIN_VOLUME);
    usePrefs.getState().setVolume("interface", 0);
    expect(usePrefs.getState().sound.volume.interface).toBe(0);
  });

  it("resolves the auto quality preset from the GPU detection", () => {
    expect(effectiveQuality("auto", null)).toBe("balanced");
    expect(effectiveQuality("auto", "high")).toBe("high");
    expect(effectiveQuality("performance", "high")).toBe("performance");
  });

  it("is a silent no-op without Web Audio (tests, old webviews)", () => {
    expect(() => {
      sfx("estop");
      sound.setCritical(true);
      sound.setCritical(false);
    }).not.toThrow();
  });

  it("boot checklist names the real steps", () => {
    expect(initialSteps(true).map((s) => s.label)).toEqual([
      "Starting services",
      "Connecting to fleet network",
      "Discovering AGVs",
      "Loading maps",
    ]);
  });
});
