import { describe, expect, it } from "vitest";

import { LIMITS } from "../lib/config";
import { gamepadToInput, keysToInput, NO_INPUT, pickInput, stickToInput, toCommand, type DriveInput } from "./teleopMath";

const held = (p: Partial<DriveInput>): DriveInput => ({ ...NO_INPUT, deadman: true, ...p });

describe("toCommand (safety-relevant)", () => {
  it("sends zero without the dead-man, whatever the stick says", () => {
    expect(toCommand({ forward: 1, left: 1, rotate: 1, deadman: false }, "normal", 1)).toEqual({ vx: 0, vy: 0, wz: 0, deadman: false });
  });

  it("never exceeds the manual speed limit, also diagonally", () => {
    const c = toCommand(held({ forward: 1, left: 1 }), "normal", 1);
    expect(Math.hypot(c.vx, c.vy)).toBeLessThanOrEqual(LIMITS.manualMaxSpeedMs + 1e-12);
    for (const frac of [1.5, Number.POSITIVE_INFINITY, Number.NaN, -1]) {
      const d = toCommand(held({ forward: 1 }), "normal", frac);
      expect(Math.abs(d.vx)).toBeLessThanOrEqual(LIMITS.manualMaxSpeedMs);
    }
    expect(Math.abs(toCommand(held({ rotate: -1 }), "normal", 1).wz)).toBeLessThanOrEqual(LIMITS.maxYawRateRadS);
  });

  it("scales with the speed slider", () => {
    expect(toCommand(held({ forward: 1 }), "normal", 0.5).vx).toBeCloseTo(LIMITS.manualMaxSpeedMs / 2);
  });

  it("crab preset moves sideways only, spin preset rotates only", () => {
    const crab = toCommand(held({ forward: 1, left: -1, rotate: 1 }), "crab", 1);
    expect(crab.vx).toBe(0);
    expect(crab.wz).toBe(0);
    expect(crab.vy).toBeCloseTo(-LIMITS.manualMaxSpeedMs);
    const spin = toCommand(held({ forward: 1, left: 1, rotate: 0.5 }), "spin", 1);
    expect(spin.vx).toBe(0);
    expect(spin.vy).toBe(0);
    expect(spin.wz).toBeCloseTo(0.5 * LIMITS.maxYawRateRadS);
  });
});

describe("input sources", () => {
  it("stick: up is forward, left is left, clamped to the unit disc, with a deadzone", () => {
    expect(stickToInput(0, -100, 100)).toEqual({ forward: 1, left: 0 });
    const s = stickToInput(-300, 0, 100);
    expect(s.left).toBeCloseTo(1);
    const d = stickToInput(200, -200, 100);
    expect(Math.hypot(d.forward, d.left)).toBeCloseTo(1);
    expect(stickToInput(3, 3, 100)).toEqual({ forward: 0, left: 0 });
  });

  it("keyboard: WASD/QE and the dead-man is any held drive key", () => {
    expect(keysToInput(new Set())).toEqual(NO_INPUT);
    expect(keysToInput(new Set(["w", "a"]))).toEqual({ forward: 1, left: 1, rotate: 0, deadman: true });
    expect(keysToInput(new Set(["s", "e"]))).toEqual({ forward: -1, left: 0, rotate: -1, deadman: true });
    expect(keysToInput(new Set(["w", "s"])).forward).toBe(0);
  });

  it("gamepad: needs LB/RB held; deadzone on sticks", () => {
    const axes = [0.05, -1, 0.5, 0];
    expect(gamepadToInput(axes, []).deadman).toBe(false);
    const g = gamepadToInput(axes, [false, false, false, false, true]);
    expect(g.deadman).toBe(true);
    expect(g.forward).toBeCloseTo(1);
    expect(g.left).toBe(0); // inside the deadzone
    expect(g.rotate).toBeLessThan(0);
  });

  it("first source with the dead-man held wins", () => {
    const screen = held({ forward: 0.2 });
    const pad = held({ forward: 0.9 });
    expect(pickInput(screen, pad)).toBe(screen);
    expect(pickInput({ ...screen, deadman: false }, pad)).toBe(pad);
    expect(pickInput(NO_INPUT, NO_INPUT)).toBe(NO_INPUT);
  });
});
