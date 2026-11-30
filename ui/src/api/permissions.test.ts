import { describe, expect, it } from "vitest";

import { ACTION_ROLES, actionsFor } from "./permissions";

// The documented role table (docs/backend_api.md §1); server/tests/test_roles.py checks the API side.
describe("role table", () => {
  it("matches the documented roles", () => {
    const by = (role: string) => Object.entries(ACTION_ROLES).filter(([, r]) => r === role).map(([a]) => a).sort();
    expect(by("admin")).toEqual(["agv_registration", "backups", "network", "reboot", "users"]);
    expect(by("engineer")).toEqual([
      "calibration", "clear_faults", "edit_maps", "home_steering", "mapping", "publish_config", "release_estop", "self_test", "tuning",
    ]);
  });
  it("is cumulative", () => {
    expect(actionsFor("operator")).not.toContain("tuning");
    expect(actionsFor("engineer")).toContain("tuning");
    expect(actionsFor("engineer")).not.toContain("users");
    expect(actionsFor("admin").length).toBe(Object.keys(ACTION_ROLES).length);
  });
});
