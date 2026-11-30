// Shown under the command bar while the telemetry WebSocket to the backend is down (P4.4). AGVs keep working without
// the PC; this tells the operator that what the screen shows may be old and that commands may not get through.
import { WifiOff } from "lucide-react";

import { useTelemetry } from "../api/telemetry";

export function ConnectionBanner() {
  const connection = useTelemetry((s) => s.connection);
  if (connection !== "closed") return null;
  return (
    <div role="alert" className="relative z-[55] flex items-center gap-3 border-b border-st-warning/50 bg-st-warning/15 px-4 py-2 text-sm text-st-warning backdrop-blur">
      <WifiOff className="h-4 w-4 shrink-0" aria-hidden />
      <span>
        <strong>No connection to the backend.</strong> Reconnecting… Values on screen may be out of date and commands
        may not reach the AGVs. The AGVs keep running their missions; use the hardware E-stops if needed.
      </span>
    </div>
  );
}
