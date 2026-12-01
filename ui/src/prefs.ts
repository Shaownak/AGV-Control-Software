// Per-device preferences of the redesigned UI (UI Transformation): appearance, motion, 3D quality, sound, shell layout.
// Persisted in localStorage like the other view preferences (useUi). No backend contract involved.
import { create } from "zustand";
import { persist } from "zustand/middleware";

import { BRANDING } from "./branding";

export type QualityChoice = "auto" | "high" | "balanced" | "performance";
export type Quality = Exclude<QualityChoice, "auto">;
export type SoundCategory = "interface" | "notifications" | "alarms";
export type FleetView = "2d" | "3d";
/** How the floor is drawn: "factory" = realistic hall (concrete, markings, racks; synthetic without a map),
 * "schematic" = the plain map with glowing guide lines. */
export type FloorStyle = "factory" | "schematic";

/** Critical alarm and E-stop sounds can be lowered to this level but never muted. */
export const ALARM_MIN_VOLUME = 0.35;

export interface SoundPrefs {
  master: number;
  volume: Record<SoundCategory, number>;
  /** Interface and notification sounds can be muted by anyone; alarms cannot (see ALARM_MIN_VOLUME). */
  muted: Record<Exclude<SoundCategory, "alarms">, boolean>;
}

interface PrefsState {
  accent: string;
  /** In-app "Reduce motion": also on when the OS asks for it. */
  reduceMotion: boolean;
  quality: QualityChoice;
  /** Detected from the GPU on first run (used when quality = auto). */
  detectedQuality: Quality | null;
  sound: SoundPrefs;
  railExpanded: boolean;
  fleetView: FleetView;
  floorStyle: FloorStyle;
  /** The boot splash plays once per app start (cold start); this flag is per page session, not persisted. */
  splashSeen: boolean;
  setAccent: (id: string) => void;
  setReduceMotion: (on: boolean) => void;
  setQuality: (q: QualityChoice) => void;
  setDetectedQuality: (q: Quality) => void;
  setMaster: (v: number) => void;
  setVolume: (c: SoundCategory, v: number) => void;
  setMuted: (c: Exclude<SoundCategory, "alarms">, on: boolean) => void;
  toggleRail: () => void;
  setFleetView: (v: FleetView) => void;
  setFloorStyle: (v: FloorStyle) => void;
  markSplashSeen: () => void;
}

export const DEFAULT_SOUND: SoundPrefs = {
  master: 0.7,
  volume: { interface: 0.45, notifications: 0.7, alarms: 0.9 },
  muted: { interface: false, notifications: false },
};

const clamp01 = (v: number) => Math.min(1, Math.max(0, v));

export const usePrefs = create<PrefsState>()(
  persist(
    (set) => ({
      accent: BRANDING.defaultAccent,
      reduceMotion: false,
      quality: "auto",
      detectedQuality: null,
      sound: DEFAULT_SOUND,
      railExpanded: true,
      fleetView: "2d",
      floorStyle: "factory",
      splashSeen: false,
      setAccent: (accent) => set({ accent: BRANDING.lockAccent ? BRANDING.defaultAccent : accent }),
      setReduceMotion: (reduceMotion) => set({ reduceMotion }),
      setQuality: (quality) => set({ quality }),
      setDetectedQuality: (detectedQuality) => set({ detectedQuality }),
      setMaster: (v) => set((s) => ({ sound: { ...s.sound, master: clamp01(v) } })),
      setVolume: (c, v) =>
        set((s) => ({
          sound: { ...s.sound, volume: { ...s.sound.volume, [c]: c === "alarms" ? Math.max(ALARM_MIN_VOLUME, clamp01(v)) : clamp01(v) } },
        })),
      setMuted: (c, on) => set((s) => ({ sound: { ...s.sound, muted: { ...s.sound.muted, [c]: on } } })),
      toggleRail: () => set((s) => ({ railExpanded: !s.railExpanded })),
      setFleetView: (fleetView) => set({ fleetView }),
      setFloorStyle: (floorStyle) => set({ floorStyle }),
      markSplashSeen: () => set({ splashSeen: true }),
    }),
    {
      name: "fcs-prefs",
      version: 3,
      // v2 (UI.19): the sidebar shows labels by default.
      migrate: (state, version) => {
        const s = (state ?? {}) as Record<string, unknown>;
        if (version < 2) s.railExpanded = true;
        if (version < 3) s.floorStyle = "factory";
        return s as unknown as PrefsState;
      },
      partialize: (s) => ({
        accent: s.accent,
        reduceMotion: s.reduceMotion,
        quality: s.quality,
        detectedQuality: s.detectedQuality,
        sound: s.sound,
        railExpanded: s.railExpanded,
        fleetView: s.fleetView,
        floorStyle: s.floorStyle,
      }),
    },
  ),
);

/** Effective quality preset (auto -> detected, else balanced). */
export function effectiveQuality(choice: QualityChoice, detected: Quality | null): Quality {
  return choice === "auto" ? (detected ?? "balanced") : choice;
}

/** True when non-essential motion must stay off (in-app toggle or OS setting). */
export function motionReduced(): boolean {
  const os = typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  return usePrefs.getState().reduceMotion || os;
}
