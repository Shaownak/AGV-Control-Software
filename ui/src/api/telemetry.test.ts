import { describe, expect, it } from "vitest";

import type { AgvStatus, AgvView, AlarmMsg, TelemetryConfig } from "./types";
import { applyMessage, emptyTelemetry, isStale, MAX_EVENTS } from "./telemetry";

const CFG: TelemetryConfig = { telemetry_hz: 10, stale_after_s: 1, offline_timeout_s: 3, user: "olga", role: "operator" };

const status = (id: number, state: AgvStatus["state"] = "IDLE"): AgvStatus => ({ agv_id: id, state, pose: { x: 1, y: 2, theta: 0 } });

const view = (id: number, ageS: number | null, online = true): AgvView => ({
  agv_id: id,
  name: `AGV-0${id}`,
  online,
  stale: false,
  status_age_s: ageS,
  info: null,
  status: ageS === null ? null : status(id),
  active_alarms: [],
});

const alarm = (id: number, code: string, active = true): AlarmMsg => ({ agv_id: id, code, severity: "error", message: "x", active });

describe("telemetry reducer", () => {
  it("loads a snapshot with receive times derived from the status age", () => {
    const now = 100_000;
    const d = applyMessage(emptyTelemetry(), { type: "snapshot", agvs: [view(1, 0.5), view(2, null, false)], config: CFG }, now);
    expect(Object.keys(d.agvs)).toEqual(["1", "2"]);
    expect(d.agvs[1]?.rx).toBe(now - 500);
    expect(d.agvs[2]?.rx).toBe(0);
    expect(d.config.user).toBe("olga");
  });

  it("status updates mark the AGV online and fresh; unknown AGVs are created", () => {
    const d = applyMessage(emptyTelemetry(), { type: "status", agv_id: 7, stale: false, status: status(7, "RUNNING_MISSION") }, 5000);
    expect(d.agvs[7]).toMatchObject({ online: true, rx: 5000, name: "AGV-07" });
    expect(d.agvs[7]?.status?.state).toBe("RUNNING_MISSION");
  });

  it("offline / online events keep the last status", () => {
    let d = applyMessage(emptyTelemetry(), { type: "status", agv_id: 1, stale: false, status: status(1) }, 1000);
    d = applyMessage(d, { type: "offline", agv_id: 1 }, 2000);
    expect(d.agvs[1]?.online).toBe(false);
    expect(d.agvs[1]?.status?.state).toBe("IDLE");
    d = applyMessage(d, { type: "online", agv_id: 1 }, 3000);
    expect(d.agvs[1]?.online).toBe(true);
  });

  it("tracks active alarms and bumps the alarm sequence", () => {
    let d = applyMessage(emptyTelemetry(), { type: "alarm", alarm: alarm(1, "BUMPER") }, 0);
    expect(Object.keys(d.alarms)).toEqual(["1:BUMPER"]);
    d = applyMessage(d, { type: "alarm", alarm: alarm(1, "BUMPER", false) }, 0);
    expect(d.alarms).toEqual({});
    expect(d.alarmSeq).toBe(2);
  });

  it("ignores re-sent active alarms and clears of unknown alarms (no refetch storm)", () => {
    let d = applyMessage(emptyTelemetry(), { type: "alarm", alarm: alarm(1, "BUMPER") }, 0);
    for (let i = 0; i < 5; i++) d = applyMessage(d, { type: "alarm", alarm: alarm(1, "BUMPER") }, 0);
    expect(d.alarmSeq).toBe(1);
    d = applyMessage(d, { type: "alarm", alarm: alarm(2, "NOPE", false) }, 0);
    expect(d.alarmSeq).toBe(1);
  });

  it("keeps the newest events, bounded", () => {
    let d = emptyTelemetry();
    for (let i = 0; i < MAX_EVENTS + 10; i++) {
      d = applyMessage(d, { type: "event", event: { agv_id: 1, kind: "state", message: String(i) } }, 0);
    }
    expect(d.events).toHaveLength(MAX_EVENTS);
    expect(d.events[0]?.message).toBe(String(MAX_EVENTS + 9));
  });

  it("does not mutate the previous state", () => {
    const before = applyMessage(emptyTelemetry(), { type: "status", agv_id: 1, stale: false, status: status(1) }, 1);
    const after = applyMessage(before, { type: "status", agv_id: 1, stale: false, status: status(1, "PAUSED") }, 2);
    expect(before.agvs[1]?.status?.state).toBe("IDLE");
    expect(after.agvs[1]?.status?.state).toBe("PAUSED");
  });
});

describe("isStale", () => {
  const live = { agv_id: 1, name: "A", online: true, info: null, status: status(1), rx: 10_000 };
  it("is fresh within stale_after_s", () => {
    expect(isStale(live, CFG, 10_900)).toBe(false);
  });
  it("is stale after stale_after_s without data", () => {
    expect(isStale(live, CFG, 11_001)).toBe(true);
  });
  it("is stale when offline, never heard of, or unknown", () => {
    expect(isStale({ ...live, online: false }, CFG, 10_000)).toBe(true);
    expect(isStale({ ...live, rx: 0 }, CFG, 10_000)).toBe(true);
    expect(isStale(undefined, CFG, 0)).toBe(true);
  });
});

describe("detections", () => {
  it("keeps the latest detections per AGV camera with the receive time", () => {
    const data = {
      v: 1,
      stamp: 1,
      agv_id: 2,
      camera: "front",
      image_width: 1280,
      image_height: 720,
      detections: [{ class_name: "person", score: 0.9, x: 1, y: 2, w: 3, h: 4, range_m: null }],
    };
    const d = applyMessage(emptyTelemetry(), { type: "detections", agv_id: 2, camera: "front", data }, 777);
    expect(d.detections["2:front"]?.rx).toBe(777);
    expect(d.detections["2:front"]?.msg.detections?.[0]?.class_name).toBe("person");
  });
});
