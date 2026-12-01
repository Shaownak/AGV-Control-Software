// Viewport helpers for laptop screens (UI.22): the layout adapts below the "wide" breakpoint (1536 px, Tailwind 2xl)
// and on short screens, so 1280x720 / 1366x768 laptops get the same clean layout as a large monitor.
import { useSyncExternalStore } from "react";

/** Width at which the full desktop layout (labelled sidebar, wide side panels) is used. */
export const WIDE_PX = 1536;
/** Below this height the cockpit HUD and drawers use their compact sizes. */
export const SHORT_PX = 860;

function subscribe(cb: () => void): () => void {
  window.addEventListener("resize", cb);
  return () => window.removeEventListener("resize", cb);
}

/** Current viewport size, re-rendering on resize. */
export function useViewport(): { w: number; h: number } {
  const key = useSyncExternalStore(
    subscribe,
    () => `${window.innerWidth}x${window.innerHeight}`,
    () => "1600x960",
  );
  const [w, h] = key.split("x").map(Number) as [number, number];
  return { w, h };
}

/** True on a large monitor (full layout), false on a laptop-size window. */
export function useWide(): boolean {
  return useViewport().w >= WIDE_PX;
}

/** True when the window is short (laptop) and vertical space must be saved. */
export function useShort(): boolean {
  return useViewport().h < SHORT_PX;
}
