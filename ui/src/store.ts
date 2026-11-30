import { create } from "zustand";
import { persist } from "zustand/middleware";

export type Screen = "fleet" | "agv" | "drive" | "map" | "missions" | "tuning" | "diagnostics" | "replay" | "settings" | "showcase";
export type Theme = "dark" | "light";

interface UiState {
  screen: Screen;
  selected: number | null;
  theme: Theme;
  showScan: boolean;
  showPaths: boolean;
  /** Camera panel: which AGV camera is open (video + detections), null = closed. */
  camera: { agvId: number; name: string } | null;
  showDetections: boolean;
  /** Extra telemetry streams a screen needs while it is open (e.g. detections of both cameras on AGV Detail). */
  extraStreams: string[];
  setExtraStreams: (s: string[]) => void;
  /** Command palette (Ctrl+K). */
  paletteOpen: boolean;
  /** Alarm drawer on the Fleet screen (bell in the command bar opens it). */
  drawerOpen: boolean;
  setPalette: (open: boolean) => void;
  setDrawer: (open: boolean) => void;
  setScreen: (s: Screen) => void;
  select: (id: number | null) => void;
  toggleTheme: () => void;
  toggleScan: () => void;
  togglePaths: () => void;
  openCamera: (agvId: number, name: string) => void;
  closeCamera: () => void;
  toggleDetections: () => void;
}

/** View preferences (theme, layers, last screen) are remembered per device. */
export const useUi = create<UiState>()(
  persist(
    (set) => ({
      screen: "fleet",
      selected: null,
      theme: "dark",
      showScan: false,
      showPaths: true,
      camera: null,
      showDetections: true,
      extraStreams: [],
      setExtraStreams: (extraStreams) => set({ extraStreams }),
      paletteOpen: false,
      drawerOpen: true,
      setPalette: (paletteOpen) => set({ paletteOpen }),
      setDrawer: (drawerOpen) => set({ drawerOpen }),
      setScreen: (screen) => set({ screen }),
      select: (selected) => set({ selected }),
      toggleTheme: () => set((s) => ({ theme: s.theme === "dark" ? "light" : "dark" })),
      toggleScan: () => set((s) => ({ showScan: !s.showScan })),
      togglePaths: () => set((s) => ({ showPaths: !s.showPaths })),
      openCamera: (agvId, name) => set({ camera: { agvId, name } }),
      closeCamera: () => set({ camera: null }),
      toggleDetections: () => set((s) => ({ showDetections: !s.showDetections })),
    }),
    { name: "fcs-ui", partialize: (s) => ({
        theme: s.theme,
        showScan: s.showScan,
        showPaths: s.showPaths,
        showDetections: s.showDetections,
        screen: s.screen,
        drawerOpen: s.drawerOpen,
      }) },
  ),
);

export type ToastKind = "info" | "success" | "error";
export interface Toast {
  id: number;
  kind: ToastKind;
  text: string;
}

interface ToastState {
  toasts: Toast[];
  push: (kind: ToastKind, text: string) => void;
  dismiss: (id: number) => void;
}

const TOAST_MS = 5000;
let toastId = 0;

export const useToasts = create<ToastState>()((set, get) => ({
  toasts: [],
  push: (kind, text) => {
    const id = ++toastId;
    set({ toasts: [...get().toasts.slice(-4), { id, kind, text }] });
    setTimeout(() => get().dismiss(id), TOAST_MS);
  },
  dismiss: (id) => set({ toasts: get().toasts.filter((t) => t.id !== id) }),
}));

export const toast = {
  info: (t: string) => useToasts.getState().push("info", t),
  ok: (t: string) => useToasts.getState().push("success", t),
  error: (t: string) => useToasts.getState().push("error", t),
};
