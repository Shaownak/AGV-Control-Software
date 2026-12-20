// What the mapping card says while an AGV maps by itself (AgvStatus.auto_map).
export interface AutoMapView {
  text: string;
  tone: "info" | "ok" | "warn";
  driving: boolean;
}

const sentence = (s: string) => (s ? s.charAt(0).toUpperCase() + s.slice(1) + (s.endsWith(".") ? "" : ".") : "");

/** null = mapping by hand (or an AGV with older software that does not report it). */
export function autoMapView(phase: string | undefined, note = ""): AutoMapView | null {
  switch (phase) {
    case "starting":
    case "running":
      return { text: `Driving by itself. ${sentence(note)}`.trim(), tone: "info", driving: true };
    case "done":
      return { text: `${sentence(note)} Give it a name and save it.`.trim(), tone: "ok", driving: false };
    case "stopped":
      return { text: `Stopped driving by itself: ${note || "no reason given"}. The map so far is kept.`, tone: "warn", driving: false };
    default:
      return null;
  }
}
