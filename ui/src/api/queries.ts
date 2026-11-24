import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import { api } from "./client";
import { useTelemetry } from "./telemetry";
import type { AgvView, AlarmRecord, CommandName, CommandReply, ControlOut } from "./types";

export const keys = {
  agvs: ["agvs"] as const,
  alarms: (active: boolean) => ["alarms", active] as const,
};

export function useAgvs() {
  return useQuery({ queryKey: keys.agvs, queryFn: ({ signal }) => api<AgvView[]>("/agvs", { signal }) });
}

/** Active alarms from the database; refetched whenever an alarm message arrives on the WebSocket. */
export function useAlarms(active = true) {
  const qc = useQueryClient();
  const seq = useTelemetry((s) => s.alarmSeq);
  useEffect(() => {
    void qc.invalidateQueries({ queryKey: ["alarms"] });
  }, [seq, qc]);
  return useQuery({
    queryKey: keys.alarms(active),
    queryFn: ({ signal }) => api<AlarmRecord[]>(`/alarms?active=${active}&limit=200`, { signal }),
  });
}

export function useAckAlarm() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api<AlarmRecord>(`/alarms/${id}/ack`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["alarms"] }),
  });
}

export interface CommandArgs {
  agvId: number;
  command: CommandName;
  params?: Record<string, unknown>;
}

export function sendCommand({ agvId, command, params = {} }: CommandArgs): Promise<CommandReply> {
  return api<CommandReply>(`/agvs/${agvId}/commands`, { method: "POST", body: { command, params } });
}

export function useCommand() {
  return useMutation({ mutationFn: sendCommand });
}

export function stopAll(reason = "STOP ALL from UI"): Promise<unknown> {
  return api("/fleet/stop-all", { method: "POST", body: { reason } });
}

export function acquireControl(agvId: number): Promise<ControlOut> {
  return api<ControlOut>(`/agvs/${agvId}/control`, { method: "POST" });
}

export function releaseControl(agvId: number): Promise<void> {
  return api<undefined>(`/agvs/${agvId}/control`, { method: "DELETE" });
}
