import { describe, expect, it } from "vitest";

import { apiBase, wsBase } from "./lib/config";
import { allStates, statusLook, TONE_CLASS } from "./status";

describe("status looks", () => {
  it("every state has a tone, an icon and a label", () => {
    for (const s of allStates()) {
      const look = statusLook(s, true, false);
      expect(TONE_CLASS[look.tone]).toBeDefined();
      expect(look.icon).toBeTruthy();
      expect(look.label.length).toBeGreaterThan(0);
    }
  });

  it("uses the agreed colours", () => {
    expect(statusLook("RUNNING_MISSION", true, false).tone).toBe("running");
    expect(statusLook("IDLE", true, false).tone).toBe("idle");
    expect(statusLook("CHARGING", true, false).tone).toBe("warning");
    expect(statusLook("ESTOP", true, false).tone).toBe("fault");
    expect(statusLook("FAULT", true, false).tone).toBe("fault");
  });

  it("offline and stale data are grey and labelled", () => {
    expect(statusLook("RUNNING_MISSION", false, false)).toMatchObject({ tone: "offline", label: "Offline" });
    expect(statusLook(undefined, true, false).tone).toBe("offline");
    expect(statusLook("RUNNING_MISSION", true, true)).toMatchObject({ tone: "offline", label: "Running (stale)" });
  });
});

describe("backend address", () => {
  it("uses 127.0.0.1 for the desktop app and local browsers", () => {
    expect(apiBase({ hostname: "tauri.localhost", protocol: "http:" })).toBe("http://127.0.0.1:8470");
    expect(apiBase({ hostname: "localhost", protocol: "http:" })).toBe("http://127.0.0.1:8470");
    expect(apiBase({ hostname: "", protocol: "tauri:" })).toBe("http://127.0.0.1:8470");
  });
  it("uses the serving PC for LAN browsers", () => {
    expect(apiBase({ hostname: "192.168.10.5", protocol: "http:" })).toBe("http://192.168.10.5:8470");
    expect(wsBase({ hostname: "192.168.10.5", protocol: "http:" })).toBe("ws://192.168.10.5:8470");
  });
});
