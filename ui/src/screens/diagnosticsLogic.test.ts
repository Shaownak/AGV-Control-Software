import { describe, expect, it } from "vitest";

import type { FaultInfo, LogRecordOut } from "../api/types";
import { filenameFromDisposition, filterFaults, filterLogs, formatUptime, windowSince, worstLevel } from "./diagnosticsLogic";

const rec = (stamp: number, level: LogRecordOut["level"], source: string, message: string): LogRecordOut => ({ stamp, level, source, message });

const fault = (code: string, category: FaultInfo["category"], title: string): FaultInfo => ({
  code,
  category,
  title,
  severity: "error",
  cause: `${title} cause`,
  fix: ["do something"],
  stops_motion: false,
  mega_bit: null,
});

describe("diagnostics helpers", () => {
  it("finds the worst health level", () => {
    expect(worstLevel([])).toBe("ok");
    expect(worstLevel([{ level: "ok" }, { level: "warn" }])).toBe("warn");
    expect(worstLevel([{ level: "warn" }, { level: "error" }, { level: "stale" }])).toBe("error");
    expect(worstLevel([{ level: "ok" }, { level: "stale" }])).toBe("stale");
  });

  it("filters logs by text (message or source), newest first", () => {
    const logs = [rec(1, "info", "agent", "booting"), rec(3, "error", "alarm", "BUMPER: Bumper hit"), rec(2, "info", "sim", "fault injected: bumper")];
    expect(filterLogs(logs, "").map((r) => r.stamp)).toEqual([3, 2, 1]);
    expect(filterLogs(logs, "BUMPER").map((r) => r.stamp)).toEqual([3, 2]);
    expect(filterLogs(logs, "  agent ").map((r) => r.stamp)).toEqual([1]);
  });

  it("searches the fault library by text and category", () => {
    const lib = [fault("BUMPER", "safety", "Bumper hit"), fault("LIDAR-FAIL", "sensors", "LiDAR not publishing"), fault("CPU-HOT", "compute", "Pi hot")];
    expect(filterFaults(lib, "", "").length).toBe(3);
    expect(filterFaults(lib, "lidar", "").map((f) => f.code)).toEqual(["LIDAR-FAIL"]);
    expect(filterFaults(lib, "", "safety").map((f) => f.code)).toEqual(["BUMPER"]);
    expect(filterFaults(lib, "cause", "compute").map((f) => f.code)).toEqual(["CPU-HOT"]);
  });

  it("parses the export file name", () => {
    expect(filenameFromDisposition('attachment; filename="agv_02_logs_20261124.log"', "x.log")).toBe("agv_02_logs_20261124.log");
    expect(filenameFromDisposition(null, "x.log")).toBe("x.log");
  });

  it("computes windows and uptime text", () => {
    expect(windowSince("15m", 1_000_000_000)).toBe(1_000_000 - 900);
    expect(formatUptime(125)).toBe("2 min");
    expect(formatUptime(3 * 3600 + 120)).toBe("3 h 2 min");
    expect(formatUptime(2 * 86400 + 3600)).toBe("2 d 1 h");
    expect(formatUptime(undefined)).toBe("–");
  });
});

describe("health score", () => {
  it("averages the checks and caps the score when anything is broken", async () => {
    const { healthScore } = await import("./diagnosticsLogic");
    expect(healthScore([])).toBeNull();
    expect(healthScore([{ level: "ok" }, { level: "ok" }])).toBe(100);
    expect(healthScore([{ level: "ok" }, { level: "warn" }])).toBe(80);
    expect(healthScore([{ level: "ok" }, { level: "ok" }, { level: "ok" }, { level: "error" }])).toBe(45);
  });
});
