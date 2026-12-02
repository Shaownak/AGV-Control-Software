// Desktop integration when running inside Tauri; browser fallbacks for LAN access.

export function isTauri(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

let permission: boolean | null = null;

/** OS notification (alarms). Silently does nothing if not permitted. */
export async function notify(title: string, body: string): Promise<void> {
  try {
    if (isTauri()) {
      const n = await import("@tauri-apps/plugin-notification");
      permission ??= (await n.isPermissionGranted()) || (await n.requestPermission()) === "granted";
      if (permission) n.sendNotification({ title, body });
      return;
    }
    if ("Notification" in window) {
      if (Notification.permission === "default") await Notification.requestPermission();
      if (Notification.permission === "granted") new Notification(title, { body });
    }
  } catch {
    /* notifications are best effort */
  }
}

/** Kiosk / full-screen toggle. */
export async function toggleFullscreen(): Promise<void> {
  if (isTauri()) {
    const { getCurrentWindow } = await import("@tauri-apps/api/window");
    const w = getCurrentWindow();
    await w.setFullscreen(!(await w.isFullscreen()));
    return;
  }
  if (document.fullscreenElement) await document.exitFullscreen();
  else await document.documentElement.requestFullscreen();
}

/** Window controls of the frameless desktop window (custom title bar). No-ops in a browser. */
export async function windowAction(action: "minimize" | "maximize" | "close"): Promise<void> {
  if (!isTauri()) return;
  const { getCurrentWindow } = await import("@tauri-apps/api/window");
  const w = getCurrentWindow();
  if (action === "minimize") await w.minimize();
  else if (action === "maximize") await w.toggleMaximize();
  else await w.close();
}

export type WindowEffect = "mica" | "acrylic" | "none";

/** Which native backdrop the shell applied (Windows 11 Mica, Windows 10 acrylic, or none). */
export async function windowEffect(): Promise<WindowEffect> {
  if (!isTauri()) return "none";
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    return await invoke<WindowEffect>("window_effect");
  } catch {
    return "none";
  }
}

/** Tell the desktop shell the first frame is painted: it shows the (initially hidden) window. No-op in a browser. */
export async function appReady(): Promise<void> {
  if (!isTauri()) return;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("app_ready");
  } catch {
    /* the shell shows the window by itself after a few seconds */
  }
}
