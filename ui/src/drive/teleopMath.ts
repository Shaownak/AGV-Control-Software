// Manual-drive input maths (pure, unit-tested). Axes: forward = +vx, left = +vy, rotate left = +wz.
// Every output is clamped to the manual limits; the backend and the AGV clamp again (safety rules 5, 6).
import type { TeleopCommand } from "../api/teleop";
import { LIMITS } from "../lib/config";

export type Preset = "normal" | "crab" | "spin";

export interface DriveInput {
  forward: number; // -1..1
  left: number; // -1..1
  rotate: number; // -1..1 (positive = counter-clockwise)
  deadman: boolean;
}

export const NO_INPUT: DriveInput = { forward: 0, left: 0, rotate: 0, deadman: false };
export const STICK_DEADZONE = 0.08;
export const GAMEPAD_DEADZONE = 0.12;
export const GAMEPAD_DEADMAN_BUTTONS = [4, 5]; // LB / RB (standard mapping): hold to drive

/** Negate without producing -0. */
function neg(v: number): number {
  return v === 0 ? 0 : -v;
}

function deadzone(v: number, dz: number): number {
  if (!Number.isFinite(v) || Math.abs(v) < dz) return 0;
  return (Math.sign(v) * (Math.abs(v) - dz)) / (1 - dz);
}

/** On-screen stick: pointer offset (px, screen y down) -> unit-disc input (up = forward, left = left). */
export function stickToInput(dxPx: number, dyPx: number, radiusPx: number): { forward: number; left: number } {
  if (radiusPx <= 0) return { forward: 0, left: 0 };
  let f = neg(dyPx / radiusPx);
  let l = neg(dxPx / radiusPx);
  const mag = Math.hypot(f, l);
  if (mag > 1) {
    f /= mag;
    l /= mag;
  }
  if (Math.hypot(f, l) < STICK_DEADZONE) return { forward: 0, left: 0 };
  return { forward: f, left: l };
}

/** WASD = translate, Q/E = rotate. Holding any drive key is the dead-man. */
export function keysToInput(keys: ReadonlySet<string>): DriveInput {
  const k = (c: string) => (keys.has(c) ? 1 : 0);
  const forward = k("w") - k("s");
  const left = k("a") - k("d");
  const rotate = k("q") - k("e");
  return { forward, left, rotate, deadman: forward !== 0 || left !== 0 || rotate !== 0 };
}

/** Standard-mapping gamepad: left stick translates, right stick X rotates, LB/RB held = dead-man. */
export function gamepadToInput(axes: readonly number[], buttonsPressed: readonly boolean[]): DriveInput {
  const deadman = GAMEPAD_DEADMAN_BUTTONS.some((i) => buttonsPressed[i] === true);
  return {
    forward: neg(deadzone(axes[1] ?? 0, GAMEPAD_DEADZONE)),
    left: neg(deadzone(axes[0] ?? 0, GAMEPAD_DEADZONE)),
    rotate: neg(deadzone(axes[2] ?? 0, GAMEPAD_DEADZONE)),
    deadman,
  };
}

/** First input source with the dead-man held wins (on-screen stick > gamepad > keyboard). */
export function pickInput(...sources: DriveInput[]): DriveInput {
  return sources.find((s) => s.deadman) ?? NO_INPUT;
}

/** Final command: preset, speed fraction (0..1) and clamping to the manual limits. No dead-man -> zero. */
export function toCommand(input: DriveInput, preset: Preset, speedFraction: number): TeleopCommand {
  if (!input.deadman) return { vx: 0, vy: 0, wz: 0, deadman: false };
  const frac = Math.min(1, Math.max(0, Number.isFinite(speedFraction) ? speedFraction : 0));
  let f = input.forward;
  let l = input.left;
  let r = input.rotate;
  if (preset === "crab") {
    f = 0; // sideways only
    r = 0;
  } else if (preset === "spin") {
    f = 0; // rotate in place only
    l = 0;
  }
  let vx = f * LIMITS.manualMaxSpeedMs * frac;
  let vy = l * LIMITS.manualMaxSpeedMs * frac;
  const speed = Math.hypot(vx, vy);
  if (speed > LIMITS.manualMaxSpeedMs) {
    vx *= LIMITS.manualMaxSpeedMs / speed;
    vy *= LIMITS.manualMaxSpeedMs / speed;
  }
  const wz = Math.min(LIMITS.maxYawRateRadS, Math.max(-LIMITS.maxYawRateRadS, r * LIMITS.maxYawRateRadS * frac));
  return { vx, vy, wz, deadman: true };
}
