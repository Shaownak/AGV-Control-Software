// Consistent status colours, each paired with an icon and a label (MASTER_PROMPT section 8):
// green running, blue idle, amber warning/charging, red fault/E-stop, grey offline.
import {
  BatteryCharging,
  CircleAlert,
  CirclePause,
  CirclePlay,
  CircleStop,
  Gamepad2,
  Loader,
  OctagonX,
  Power,
  type LucideIcon,
  WifiOff,
} from "lucide-react";

import type { AgvState } from "./generated/fleet_api";

export type Tone = "running" | "idle" | "warning" | "fault" | "offline";

export interface StatusLook {
  tone: Tone;
  label: string;
  icon: LucideIcon;
}

const LOOKS: Record<AgvState, StatusLook> = {
  BOOTING: { tone: "idle", label: "Booting", icon: Loader },
  HOMING: { tone: "idle", label: "Homing", icon: Loader },
  IDLE: { tone: "idle", label: "Idle", icon: CircleStop },
  RUNNING_MISSION: { tone: "running", label: "Running", icon: CirclePlay },
  MANUAL: { tone: "running", label: "Manual", icon: Gamepad2 },
  PAUSED: { tone: "warning", label: "Paused", icon: CirclePause },
  CHARGING: { tone: "warning", label: "Charging", icon: BatteryCharging },
  ESTOP: { tone: "fault", label: "E-stop", icon: OctagonX },
  FAULT: { tone: "fault", label: "Fault", icon: CircleAlert },
  OFFLINE: { tone: "offline", label: "Offline", icon: WifiOff },
};

const OFFLINE = LOOKS.OFFLINE;
export const STALE_LOOK: StatusLook = { tone: "offline", label: "Stale", icon: Power };

export function statusLook(state: AgvState | undefined, online: boolean, stale: boolean): StatusLook {
  if (!online || state === undefined) return OFFLINE;
  const look = LOOKS[state];
  return stale ? { ...look, tone: "offline", label: `${look.label} (stale)` } : look;
}

/** CSS colour token per tone (Tailwind theme colours in index.css). */
export const TONE_CLASS: Record<Tone, { text: string; bg: string; border: string; hex: number }> = {
  running: { text: "text-st-running", bg: "bg-st-running/15", border: "border-st-running/50", hex: 0x22c55e },
  idle: { text: "text-st-idle", bg: "bg-st-idle/15", border: "border-st-idle/50", hex: 0x3b82f6 },
  warning: { text: "text-st-warning", bg: "bg-st-warning/15", border: "border-st-warning/50", hex: 0xf59e0b },
  fault: { text: "text-st-fault", bg: "bg-st-fault/15", border: "border-st-fault/50", hex: 0xef4444 },
  offline: { text: "text-st-offline", bg: "bg-st-offline/15", border: "border-st-offline/50", hex: 0x6b7280 },
};

export function allStates(): AgvState[] {
  return Object.keys(LOOKS) as AgvState[];
}
