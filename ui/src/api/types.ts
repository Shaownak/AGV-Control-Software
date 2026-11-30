// Shapes of backend responses that are not typed in the OpenAPI schema (they are built from the live
// registry, see server/src/fcs_server/registry.py `_view`).
import type { components } from "../generated/api";
import type {
  AgvInfo,
  AgvStatus,
  AlarmMsg,
  DetectionsMsg,
  EventMsg,
  PathMsg,
  Role,
  ScanMsg,
  SonarMsg,
} from "../generated/fleet_api";

export type { AgvInfo, AgvStatus, AlarmMsg, DetectionsMsg, EventMsg, PathMsg, Role, ScanMsg, SonarMsg };

export interface AgvView {
  agv_id: number;
  name: string;
  online: boolean;
  stale: boolean;
  status_age_s: number | null;
  info: AgvInfo | null;
  status: AgvStatus | null;
  active_alarms: AlarmMsg[];
  last_seen?: number;
}

export type User = components["schemas"]["UserOut"];
export type TokenOut = components["schemas"]["TokenOut"];
export type AlarmRecord = components["schemas"]["AlarmOut"];
export type CommandReply = components["schemas"]["CommandReply"];
export type CommandName = components["schemas"]["CommandName"];
export type ReplayOut = components["schemas"]["ReplayOut"];
export type ReplayEventOut = components["schemas"]["ReplayEvent"];
export type JournalSyncOut = components["schemas"]["SyncOut"];
export type ControlOut = components["schemas"]["ControlOut"];

export type PublishOut = components["schemas"]["PublishOut"];
export type PublishResult = components["schemas"]["PublishResult"];
export type GoalBody = components["schemas"]["GoalBody"];
export type GoalOut = components["schemas"]["GoalOut"];
export type MapImport = components["schemas"]["MapImport"];
export type ConfigItem = components["schemas"]["ConfigItem"];
export type FaultInfo = components["schemas"]["FaultInfo"];
export type FaultView = components["schemas"]["FaultView"];
export type DiagnosticsOut = components["schemas"]["DiagnosticsOut"];
export type HealthReportOut = components["schemas"]["HealthReport"];
export type HealthCheckOut = components["schemas"]["HealthCheck"];
export type LogsOut = components["schemas"]["LogsOut"];
export type LogRecordOut = components["schemas"]["LogRecord"];
export type EventRecord = components["schemas"]["EventOut"];
export type VideoReply = components["schemas"]["VideoReply"];
export type VideoAction = components["schemas"]["VideoAction"];

/** Map metadata (server/src/fcs_server/documents.py `map_meta`). */
export interface MapMeta {
  map_id: string;
  version: number;
  name: string;
  resolution_m: number;
  origin: { x: number; y: number; theta: number };
  width: number;
  height: number;
  size_m: [number, number];
  occupied_thresh: number;
  free_thresh: number;
  checksum: string;
  source_agv: number | null;
  created_at: number;
  created_by: string;
  image_bytes: number;
}

/** Route graph / mission list entry (documents.py `DocStore.info`). */
export interface DocInfo {
  doc_id: string;
  version: number;
  ref_id: string;
  checksum: string;
  created_at: number;
  created_by: string;
}

export const ROLE_RANK: Record<Role, number> = { operator: 0, engineer: 1, admin: 2 };

export function roleAllows(role: Role | undefined, required: Role): boolean {
  return role !== undefined && ROLE_RANK[role] >= ROLE_RANK[required];
}

/** Messages on /ws/telemetry (docs/backend_api.md §3). */
export interface TelemetryConfig {
  telemetry_hz: number;
  stale_after_s: number;
  offline_timeout_s: number;
  user: string;
  role: Role;
}

export type TelemetryMessage =
  | { type: "snapshot"; agvs: AgvView[]; config: TelemetryConfig }
  | { type: "status"; agv_id: number; stale: boolean; status: AgvStatus }
  | { type: "online" | "offline"; agv_id: number }
  | { type: "alarm"; alarm: AlarmMsg }
  | { type: "alarm_ack"; alarm: AlarmRecord }
  | { type: "event"; event: EventMsg }
  | { type: "scan"; agv_id: number; data: ScanMsg }
  | { type: "sonar"; agv_id: number; data: SonarMsg }
  | { type: "path"; agv_id: number; data: PathMsg }
  | { type: "detections"; agv_id: number; camera: string; data: DetectionsMsg }
  | { type: "dropped"; count: number };
