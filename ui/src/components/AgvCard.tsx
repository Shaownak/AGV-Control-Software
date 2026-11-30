import { Battery, BatteryCharging, BatteryLow, Cable, Wifi, WifiOff } from "lucide-react";
import { memo } from "react";

import type { AgvLive } from "../api/telemetry";
import { cn, formatAge } from "../lib/utils";
import { statusLook, TONE_CLASS } from "../status";
import { StatusBadge } from "./StatusBadge";

const LOW_BATTERY_PCT = 20;

interface AgvCardProps {
  agv: AgvLive;
  stale: boolean;
  now: number;
  selected: boolean;
  onSelect: (agvId: number) => void;
}

/** Memoized: a status of one AGV re-renders only its card (the store keeps other AGVs' objects unchanged). */
export const AgvCard = memo(function AgvCard({ agv, stale, now, selected, onSelect }: AgvCardProps) {
  const st = agv.status;
  const look = statusLook(st?.state, agv.online, stale);
  const battery = st?.battery?.pct;
  const charging = st?.battery?.charging ?? false;
  const BatteryIcon = charging ? BatteryCharging : battery !== undefined && battery < LOW_BATTERY_PCT ? BatteryLow : Battery;
  const link = st?.link;
  const LinkIcon = !agv.online ? WifiOff : link?.type === "wired" ? Cable : Wifi;
  const prog = st?.mission ?? null;

  return (
    <button
      type="button"
      onClick={() => onSelect(agv.agv_id)}
      aria-pressed={selected}
      className={cn(
        "w-full rounded-lg border bg-panel p-3 text-left transition-colors",
        selected ? "border-st-idle ring-2 ring-st-idle/40" : "border-border hover:border-muted",
        stale && "opacity-70",
      )}
      data-testid={`agv-card-${agv.agv_id}`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="font-semibold">{agv.name}</span>
        <StatusBadge look={look} />
      </div>
      <div className="mt-2 grid grid-cols-2 gap-1 text-xs text-muted">
        <span className={cn("flex items-center gap-1", battery !== undefined && battery < LOW_BATTERY_PCT && TONE_CLASS.warning.text)}>
          <BatteryIcon className="h-4 w-4" aria-hidden />
          {battery !== undefined ? `${Math.round(battery)} %` : "–"}
        </span>
        <span className="flex items-center gap-1" title="Link">
          <LinkIcon className="h-4 w-4" aria-hidden />
          {agv.online ? `${link?.type ?? "?"}${link?.rssi_dbm != null ? ` ${Math.round(link.rssi_dbm)} dBm` : ""}` : "offline"}
        </span>
        <span className="col-span-2 truncate">{prog?.mission_id ? `Mission ${prog.mission_id} · step ${(prog.step ?? 0) + 1}/${prog.step_count ?? 0}` : "No mission"}</span>
        {stale && <span className="col-span-2 text-st-offline">Last data {formatAge(agv.rx ? (now - agv.rx) / 1000 : null)}</span>}
      </div>
    </button>
  );
});
