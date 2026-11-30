import { describe, expect, it } from "vitest";

import { allErrors, describeRule, newRule, normalizeRule, parseIds, publishLines, ruleErrors, type RuleDraft } from "./settingsLogic";

const slow: RuleDraft = { name: "p", class_name: "person", zone: "ahead", within_m: 3, action: "slow", speed_m_s: 0.2, min_score: 0.5, hold_s: 1 };

describe("detection rule drafts", () => {
  it("validates like the backend", () => {
    expect(ruleErrors(slow, [slow])).toEqual([]);
    expect(ruleErrors({ ...slow, speed_m_s: 0.8 }, [slow])[0]).toMatch(/slow speed/);
    expect(ruleErrors({ ...slow, within_m: 25 }, [slow])[0]).toMatch(/distance/);
    expect(ruleErrors({ ...slow, name: "bad name" }, [slow])[0]).toMatch(/name/);
    expect(allErrors([slow, { ...slow }])).toHaveLength(2); // duplicate name on both
    expect(ruleErrors({ ...slow, action: "stop", speed_m_s: null }, [slow])).toEqual([]);
  });

  it("normalizes speed by action and describes rules", () => {
    expect(normalizeRule({ ...slow, action: "stop" })).not.toHaveProperty("speed_m_s");
    expect(normalizeRule({ ...slow, speed_m_s: null }).speed_m_s).toBe(0.2);
    expect(describeRule(slow)).toBe("person within 3 m ahead → slow to 0.2 m/s");
    const a = newRule([]);
    expect(newRule([a]).name).not.toBe(a.name);
  });
});

describe("roster ids and publish results", () => {
  it("parses AGV id lists", () => {
    expect(parseIds("3, 1 2")).toEqual([1, 2, 3]);
    expect(parseIds("")).toMatch(/at least one/);
    expect(parseIds("1, x")).toMatch(/whole numbers/);
    expect(parseIds("1 1")).toMatch(/twice/);
  });

  it("lists results per AGV", () => {
    expect(publishLines({ "2": { ok: false, message: "no answer" }, "1": { ok: true, message: "stored" } })).toEqual([
      { agv: "AGV-01", ok: true, message: "stored" },
      { agv: "AGV-02", ok: false, message: "no answer" },
    ]);
  });
});
