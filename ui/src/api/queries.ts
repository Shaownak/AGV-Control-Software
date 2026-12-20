import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import { api } from "./client";
import { useTelemetry } from "./telemetry";
import type { RouteGraph } from "../generated/fleet_api";
import type {
  AgvView,
  AlarmRecord,
  CommandName,
  CommandReply,
  ControlOut,
  DiagnosticsOut,
  DocInfo,
  EventRecord,
  FaultInfo,
  GoalBody,
  GoalOut,
  JournalSyncOut,
  LogsOut,
  MapImport,
  MapMeta,
  PublishOut,
  ReplayOut,
} from "./types";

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

// ------------------------------------------------------------------ Map Studio (P1.7)

export const mapKeys = {
  maps: ["maps"] as const,
  routeGraphs: ["route-graphs"] as const,
  routeGraph: (id: string) => ["route-graphs", id] as const,
};

export function useMaps() {
  return useQuery({ queryKey: mapKeys.maps, queryFn: ({ signal }) => api<MapMeta[]>("/maps", { signal }) });
}

export function useRouteGraphs() {
  return useQuery({ queryKey: mapKeys.routeGraphs, queryFn: ({ signal }) => api<DocInfo[]>("/route-graphs", { signal }) });
}

/** Latest version of the first route graph drawn on `mapId` (read-only overlay; the editor comes in P3.1). */
export function useRouteGraphForMap(mapId: string | null) {
  const graphs = useRouteGraphs();
  const id = mapId ? graphs.data?.find((g) => g.ref_id === mapId)?.doc_id : undefined;
  return useQuery({
    queryKey: mapKeys.routeGraph(id ?? ""),
    queryFn: ({ signal }) => api<RouteGraph>(`/route-graphs/${encodeURIComponent(id ?? "")}`, { signal }),
    enabled: !!id,
  });
}

export function useImportMap() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: MapImport) => api<MapMeta>("/maps/import", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: mapKeys.maps }),
  });
}

export function useDeleteMap() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (mapId: string) => api<undefined>(`/maps/${encodeURIComponent(mapId)}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: mapKeys.maps }),
  });
}

export function usePublishMap() {
  return useMutation({
    mutationFn: ({ mapId, agvIds, activate }: { mapId: string; agvIds: number[]; activate: boolean }) =>
      api<PublishOut>(`/maps/${encodeURIComponent(mapId)}/publish`, { method: "POST", body: { agv_ids: agvIds, activate } }),
  });
}

/** `auto`: the AGV explores by itself until nothing reachable is left. */
export function startMapping(agvId: number, auto = false): Promise<CommandReply> {
  return api<CommandReply>(`/agvs/${agvId}/mapping/start`, { method: "POST", body: { auto } });
}

export function useStopMapping() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ agvId, mapId, name }: { agvId: number; mapId: string; name: string }) =>
      api<MapMeta>(`/agvs/${agvId}/mapping/stop`, { method: "POST", body: { map_id: mapId, name } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: mapKeys.maps }),
  });
}

export function sendGoal(agvId: number, goal: GoalBody): Promise<GoalOut> {
  return api<GoalOut>(`/agvs/${agvId}/goal`, { method: "POST", body: goal });
}

// ------------------------------------------------------------------ Diagnostics (P2.4)

export function useFaultLibrary() {
  return useQuery({ queryKey: ["faults"], queryFn: ({ signal }) => api<FaultInfo[]>("/faults", { signal }), staleTime: Infinity });
}

/** Health, decoded faults and alarms of one AGV, refreshed every 2 s while shown. */
export function useDiagnostics(agvId: number | null) {
  return useQuery({
    queryKey: ["diagnostics", agvId],
    queryFn: ({ signal }) => api<DiagnosticsOut>(`/agvs/${agvId ?? 0}/diagnostics`, { signal }),
    enabled: agvId != null,
    refetchInterval: 2000,
  });
}

export function useAgvLogs(agvId: number | null, since: number, minLevel: string) {
  return useQuery({
    queryKey: ["logs", agvId, Math.floor(since / 60), minLevel],
    queryFn: ({ signal }) => api<LogsOut>(`/logs/${agvId ?? 0}?since=${since}&min_level=${minLevel}&limit=2000`, { signal }),
    enabled: agvId != null,
    retry: false,
  });
}

export function useAgvEvents(agvId: number | null) {
  return useQuery({
    queryKey: ["events", agvId],
    queryFn: ({ signal }) => api<EventRecord[]>(`/events?agv_id=${agvId ?? 0}&limit=200`, { signal }),
    enabled: agvId != null,
    refetchInterval: 5000,
  });
}

/** Recorded tracks and events of a time window (Replay, P4.2). */
export function useReplay(since: number | null, until: number | null) {
  return useQuery({
    queryKey: ["replay", since, until],
    queryFn: ({ signal }) => api<ReplayOut>(`/replay?since=${since ?? 0}&until=${until ?? 0}`, { signal }),
    enabled: since != null && until != null && until > since,
    retry: false,
    staleTime: Infinity,
  });
}

/** How far the PC has read each AGV's journal (log upload after reconnect). */
export function useJournalSync() {
  return useQuery({
    queryKey: ["journal-sync"],
    queryFn: ({ signal }) => api<JournalSyncOut[]>("/journal/sync", { signal }),
    refetchInterval: 5000,
  });
}
