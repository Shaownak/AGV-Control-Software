import { useEffect } from "react";

import { useTelemetry, type AgvLive } from "../api/telemetry";
import { installGlobalSounds, sfx } from "./engine";

/** Sound for fleet events, from telemetry transitions (never per message). Critical alarms are driven by
 * SafetyBanners (they repeat until acknowledged). */
export function useSoundEvents(): void {
  useEffect(() => installGlobalSounds(), []);
  useEffect(() => {
    let prev: Record<number, AgvLive> = useTelemetry.getState().agvs;
    let prevAlarms = useTelemetry.getState().alarms;
    let ready = false;
    // The first snapshot is not "news": wait a moment before AGVs appearing count as connections.
    const t = setTimeout(() => (ready = true), 1500);
    const unsub = useTelemetry.subscribe((s) => {
      if (s.agvs !== prev) {
        for (const [id, a] of Object.entries(s.agvs)) {
          const p = prev[Number(id)];
          if (!p) continue;
          if (ready && p.online !== a.online) sfx(a.online ? "connected" : "disconnected");
          const was = p.status?.state;
          const now = a.status?.state;
          if (now === "ESTOP" && was !== "ESTOP" && was !== undefined) sfx("estop");
          const pm = p.status?.mission?.state;
          const nm = a.status?.mission?.state;
          if (nm !== pm && ready) {
            if (nm === "running" && (pm === "none" || pm === "done" || pm === "cancelled" || pm === undefined)) sfx("missionStart");
            else if (nm === "done") sfx("missionDone");
          }
        }
        prev = s.agvs;
      }
      if (s.alarms !== prevAlarms) {
        for (const [k, a] of Object.entries(s.alarms)) {
          if (!(k in prevAlarms) && ready && (a.severity === "warning" || a.severity === "error")) sfx("warning");
        }
        prevAlarms = s.alarms;
      }
    });
    return () => {
      clearTimeout(t);
      unsub();
    };
  }, []);
}
