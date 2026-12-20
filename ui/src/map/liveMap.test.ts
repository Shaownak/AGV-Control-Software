import { describe, expect, it } from "vitest";

import { applyMessage, emptyTelemetry, type AgvLive, type TelemetryData } from "../api/telemetry";
import { emptyExtent, hasRealAgv, pickMappingAgv, steppedExtent } from "./liveMap";
import { occupancyFromGray } from "./mapData";

const agv = (id: number, o: { mapping?: boolean; map_id?: string; online?: boolean; simulated?: boolean } = {}): AgvLive => ({
  agv_id: id,
  name: `AGV-${id}`,
  online: o.online ?? true,
  info: { agv_id: id, name: "", simulated: o.simulated },
  status: { agv_id: id, state: "IDLE", mapping: o.mapping ?? false, map_id: o.map_id ?? "" },
  rx: 1,
});
const fleet = (...l: AgvLive[]) => Object.fromEntries(l.map((a) => [a.agv_id, a]));

describe("pickMappingAgv", () => {
  it("shows the mapping AGV, the selected one first", () => {
    expect(pickMappingAgv(fleet(agv(1)), 1)).toBeNull();
    expect(pickMappingAgv(fleet(agv(1), agv(2, { mapping: true })), null)).toBe(2);
    expect(pickMappingAgv(fleet(agv(1, { mapping: true }), agv(2, { mapping: true })), 2)).toBe(2);
  });
  it("does not replace the map other AGVs work on, unless selected or in Map Studio", () => {
    const f = fleet(agv(1, { map_id: "hall" }), agv(2, { mapping: true }));
    expect(pickMappingAgv(f, null)).toBeNull();
    expect(pickMappingAgv(f, 2)).toBe(2);
    expect(pickMappingAgv(f, null, true)).toBe(2);
  });
  it("ignores an AGV that went offline while mapping", () => {
    expect(pickMappingAgv(fleet(agv(1, { mapping: true, online: false })), 1)).toBeNull();
  });
});

describe("hasRealAgv", () => {
  it("is true only for an AGV that says it is not simulated", () => {
    expect(hasRealAgv(fleet(agv(1, { simulated: true }), agv(2)))).toBe(false); // 2: no info yet
    expect(hasRealAgv(fleet(agv(1, { simulated: true }), agv(2, { simulated: false })))).toBe(true);
  });
});

describe("trail", () => {
  const send = (d: TelemetryData, x: number, mapping: boolean) =>
    applyMessage(d, { type: "status", agv_id: 1, status: { agv_id: 1, state: "MANUAL", pose: { x, y: 0, theta: 0 }, mapping } } as Parameters<typeof applyMessage>[1], 0);
  it("records the driven path while mapping and forgets it afterwards", () => {
    let d = send(emptyTelemetry(), 0, false);
    expect(d.trails[1]).toBeUndefined();
    for (const x of [0, 0.01, 0.06, 0.2]) d = send(d, x, true);
    expect(d.trails[1]).toEqual([[0, 0], [0.06, 0], [0.2, 0]]);
    expect(send(d, 0.3, false).trails[1]).toBeUndefined();
  });
});

describe("maps", () => {
  it("keeps free, occupied and unexplored cells apart", () => {
    const rgba = new Uint8ClampedArray([254, 205, 0, 254].flatMap((v) => [v, v, v, 255]));
    const meta = { map_id: "m", version: 0, resolution_m: 0.05, origin: { x: 0, y: 0 }, width: 4, height: 1 };
    const g = occupancyFromGray(rgba, 4, 1, meta, 1);
    expect([...g.free]).toEqual([1, 0, 0, 1]);
    expect([...g.cells]).toEqual([0, 0, 1, 0]);
    expect([...occupancyFromGray(rgba, 4, 1, meta, 2).free]).toEqual([1, 0]); // a wall wins over free
  });
  it("keeps the empty floor still while the AGV drives, and finds it again after its position starts over", () => {
    expect(emptyExtent(0, 0)).toEqual([-6, -6, 6, 6]);
    expect(emptyExtent(2.5, -2.9)).toEqual([-6, -6, 6, 6]);
    expect(emptyExtent(14, 0)).toEqual([6, -6, 18, 6]);
  });
  it("grows the camera extent in 5 m steps in every direction", () => {
    expect(steppedExtent([-0.2, 0.1, 4.9, 5.1])).toEqual([-5, 0, 5, 10]);
  });
});
