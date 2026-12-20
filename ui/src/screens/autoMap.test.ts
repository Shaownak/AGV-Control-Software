import { describe, expect, it } from "vitest";

import { autoMapView } from "./autoMap";

describe("autoMapView", () => {
  it("is silent when mapping by hand or when the AGV does not report it", () => {
    expect(autoMapView("off")).toBeNull();
    expect(autoMapView(undefined)).toBeNull();
  });
  it("offers the stop button exactly while the AGV drives itself", () => {
    expect(autoMapView("starting", "x")?.driving).toBe(true);
    expect(autoMapView("running", "driving to unexplored floor 2.0 m away")).toEqual({
      text: "Driving by itself. Driving to unexplored floor 2.0 m away.", tone: "info", driving: true,
    });
    expect(autoMapView("done", "map complete after 7 stops")?.driving).toBe(false);
  });
  it("says why it stopped and that the map is kept", () => {
    const v = autoMapView("stopped", "motion was disabled");
    expect(v?.text).toContain("motion was disabled");
    expect(v?.text).toContain("kept");
    expect(v?.tone).toBe("warn");
  });
});
