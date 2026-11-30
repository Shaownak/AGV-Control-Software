// Who may do what in the UI: one table, the same as docs/backend_api.md §1 and server/tests/test_roles.py. The UI
// disables what the user's role may not do; the backend refuses it anyway (and the AGV checks again for E-stop
// release, reboot, mapping and calibration).
import { useAuth } from "./auth";
import type { Role } from "./types";

export const ACTION_ROLES = {
  view: "operator",
  acknowledge_alarms: "operator",
  stop: "operator", // pause, resume, soft E-stop, STOP ALL
  speed_limit: "operator",
  goto: "operator",
  missions_run: "operator",
  manual_drive: "operator",
  release_estop: "engineer",
  clear_faults: "engineer",
  self_test: "engineer",
  home_steering: "engineer",
  mapping: "engineer",
  edit_maps: "engineer", // maps, routes, missions, roster, detection rules
  publish_config: "engineer",
  tuning: "engineer", // parameters, versions, rollback
  calibration: "engineer",
  users: "admin",
  agv_registration: "admin",
  network: "admin",
  backups: "admin",
  reboot: "admin",
} as const satisfies Record<string, Role>;

export type Action = keyof typeof ACTION_ROLES;

export function actionsFor(role: Role): Action[] {
  const rank: Record<Role, number> = { operator: 0, engineer: 1, admin: 2 };
  return (Object.keys(ACTION_ROLES) as Action[]).filter((a) => rank[ACTION_ROLES[a]] <= rank[role]);
}

export function useCan(action: Action): boolean {
  return useAuth((s) => s.can(ACTION_ROLES[action]));
}
