import { useEffect, useRef } from "react";

import { useAuth } from "./api/auth";
import { TelemetrySocket, useTelemetry } from "./api/telemetry";
import { runCommand } from "./hooks";
import { notify } from "./native";
import { useUi } from "./store";

const NOTIFY_SEVERITIES = new Set(["error", "critical"]);

/** Owns the telemetry WebSocket for the logged-in session, its stream subscriptions and alarm notifications. */
export function useLiveTelemetry(): void {
  const token = useAuth((s) => s.token);
  const socketRef = useRef<TelemetrySocket | null>(null);
  const { showPaths, showScan, selected, camera, extraStreams } = useUi();

  useEffect(() => {
    if (!token) return;
    const socket = new TelemetrySocket(token);
    socketRef.current = socket;
    const off = socket.onMessage((msg) => {
      if (msg.type === "alarm" && msg.alarm.active && NOTIFY_SEVERITIES.has(msg.alarm.severity)) {
        const name = useTelemetry.getState().agvs[msg.alarm.agv_id]?.name ?? `AGV ${msg.alarm.agv_id}`;
        void notify(`${name}: ${msg.alarm.code}`, msg.alarm.message);
      }
    });
    socket.start();
    return () => {
      off();
      socket.stop();
      socketRef.current = null;
      useTelemetry.getState().reset();
    };
  }, [token]);

  useEffect(() => {
    const streams: string[] = [];
    if (showPaths) streams.push("path:*");
    if (showScan && selected != null) streams.push(`scan:${selected}`);
    if (camera) streams.push(`detections:${camera.agvId}`);
    for (const x of extraStreams) if (!streams.includes(x)) streams.push(x);
    socketRef.current?.setStreams(streams);
  }, [showPaths, showScan, selected, camera, extraStreams, token]);
}

function typing(e: KeyboardEvent): boolean {
  const t = e.target as HTMLElement | null;
  return !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable);
}

/** Space = pause/resume the selected AGV, Esc = soft E-stop the selected AGV (MASTER_PROMPT section 8). */
export function useShortcuts(): void {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (typing(e) || e.repeat || document.querySelector("[role=dialog]")) return;
      const id = useUi.getState().selected;
      if (id == null) return;
      const agv = useTelemetry.getState().agvs[id];
      if (!agv?.online) return;
      if (e.key === "Escape") {
        e.preventDefault();
        void runCommand({ agvId: id, command: "soft_estop" }, `${agv.name}: soft E-stop latched (Esc)`);
      } else if (e.key === " ") {
        e.preventDefault();
        const state = agv.status?.state;
        if (state === "PAUSED") void runCommand({ agvId: id, command: "resume" }, `${agv.name}: resumed`);
        else if (state === "RUNNING_MISSION") void runCommand({ agvId: id, command: "pause" }, `${agv.name}: paused`);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
}
