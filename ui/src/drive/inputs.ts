import { useCallback, useEffect, useRef } from "react";

import { gamepadToInput, keysToInput, NO_INPUT, type DriveInput } from "./teleopMath";

const DRIVE_KEYS = new Set(["w", "a", "s", "d", "q", "e"]);

function typingInField(e: KeyboardEvent): boolean {
  const t = e.target as HTMLElement | null;
  return !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable);
}

/** Tracks held WASD/QE keys; returns a getter so the 20 Hz loop reads without re-rendering. */
export function useKeyboardDrive(enabled: boolean): () => DriveInput {
  const keys = useRef(new Set<string>());
  useEffect(() => {
    const held = keys.current;
    if (!enabled) {
      held.clear();
      return;
    }
    const down = (e: KeyboardEvent) => {
      const k = e.key.toLowerCase();
      if (!DRIVE_KEYS.has(k) || typingInField(e) || e.ctrlKey || e.altKey || e.metaKey) return;
      held.add(k);
      e.preventDefault();
    };
    const up = (e: KeyboardEvent) => held.delete(e.key.toLowerCase());
    const clear = () => held.clear(); // window lost focus: stop
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", clear);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
      window.removeEventListener("blur", clear);
      held.clear();
    };
  }, [enabled]);
  return useCallback(() => keysToInput(keys.current), []);
}

/** Current input of the first connected gamepad (browser Gamepad API). */
export function readGamepad(): { input: DriveInput; connected: boolean } {
  const pads = typeof navigator !== "undefined" && "getGamepads" in navigator ? navigator.getGamepads() : [];
  const pad = Array.from(pads).find((p): p is Gamepad => p !== null && p.connected);
  if (!pad) return { input: NO_INPUT, connected: false };
  return { input: gamepadToInput(pad.axes, pad.buttons.map((b) => b.pressed)), connected: true };
}
