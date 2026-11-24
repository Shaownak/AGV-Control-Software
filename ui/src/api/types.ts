// Shapes of backend responses that are not typed in the OpenAPI schema (they are built from the live
// registry, see server/src/fcs_server/registry.py `_view`).
import type { components } from "../generated/api";
import type { AgvInfo, AgvStatus, AlarmMsg, EventMsg, PathMsg, Role, ScanMsg } from "../generated/fleet_api";

export type { AgvInfo, AgvStatus, AlarmMsg, EventMsg, PathMsg, Role, ScanMsg };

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
export type ControlOut = components["schemas"]["ControlOut"];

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
  | { type: "path"; agv_id: number; data: PathMsg }
  | { type: "dropped"; count: number };
