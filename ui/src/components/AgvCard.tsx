import { BatteryCharging, Cable, Route, Wifi, WifiOff } from "lucide-react";
import { memo } from "react";

import type { AgvLive } from "../api/telemetry";
import { BatteryRing, LOW_BATTERY_PCT, SignalBars } from "../design-system/DataViz";
import { estimateMinutes, formatMinutes, useKpiHistory } from "../fleet/kpis";
import { cn, formatAge } from "../lib/utils";
import { statusLook, TONE_CLASS } from "../status";
import { AgvGlyph } from "./AgvGlyph";
import { StatusBadge } from "./StatusBadge";

interface AgvCardProps {
  agv: AgvLive;
  stale: boolean;
  now: number;
  selected: boolean;
  onSelect: (agvId: number) => void;
  onOpen?: (agvId: number) => void;
}

/** Memoized: a status of one AGV re-renders only its card (the store keeps other AGVs' objects unchanged). */
export const AgvCard = memo(function AgvCard({ agv, stale, now, selected, onSelect, onOpen }: AgvCardProps) {
  const st = agv.status;
  const look = statusLook(st?.state, agv.online, stale);
  const battery = st?.battery?.pct;
  const charging = st?.battery?.charging ?? false;
  const samples = useKpiHistory((s) => s.battery[agv.agv_id]);
  const eta = battery !== undefined ? formatMinutes(estimateMinutes(samples ?? [], charging)) : "";
  const link = st?.link;
  const LinkIcon = !agv.online ? WifiOff : link?.type === "wired" ? Cable : Wifi;
  const prog = st?.mission ?? null;
  const stepCount = prog?.step_count ?? 0;
  const progress = prog?.mission_id && stepCount ? Math.min(1, ((prog.step ?? 0) + (prog.state === "done" ? 1 : 0.5)) / stepCount) : 0;
  const tone = TONE_CLASS[look.tone];
  const fault = look.tone === "fault";

  return (
    <button
      type="button"
      onClick={() => onSelect(agv.agv_id)}
      onDoubleClick={() => onOpen?.(agv.agv_id)}
      aria-pressed={selected}
      className={cn(
        "group relative w-full overflow-hidden rounded-xl border p-3 text-left transition-[transform,box-shadow,border-color,background-color] duration-200",
        "bg-panel shadow-[inset_0_1px_0_var(--fcs-highlight)] backdrop-blur-xl hover:-translate-y-0.5",
        selected ? "border-accent/70 glow-accent" : "border-border hover:border-border-strong hover:shadow-[var(--fcs-shadow)]",
        fault && !selected && "border-[#ef4444]/60 shadow-[0_0_22px_-8px_rgb(239_68_68/0.8)]",
        stale && "opacity-70",
      )}
      data-testid={`agv-card-${agv.agv_id}`}
    >
      {/* state-coloured edge */}
      <span className={cn("absolute inset-y-2 left-0 w-1 rounded-r-full", tone.text)} style={{ background: "currentColor" }} aria-hidden />
      <div className="flex items-center gap-3 pl-1.5">
        <AgvGlyph tone={look.tone} size={40} />
        <div className="min-w-0 grow">
          <div className="truncate font-semibold tracking-tight">{agv.name}</div>
          <div className="mt-1 flex items-center gap-2">
            <StatusBadge look={look} />
          </div>
        </div>
        <BatteryRing pct={battery} charging={charging} size={42} />
      </div>
      <div className="mt-2.5 space-y-1.5 pl-1.5 text-xs text-muted">
        <div className="flex items-center gap-1.5" title="Link">
          <SignalBars rssi={link?.rssi_dbm} wired={link?.type === "wired"} online={agv.online} />
          <LinkIcon className="h-3.5 w-3.5" aria-hidden />
          <span className="font-mono">{agv.online ? `${link?.type ?? "?"}${link?.rssi_dbm != null ? ` ${Math.round(link.rssi_dbm)} dBm` : ""}` : "offline"}</span>
        </div>
        <div className="flex items-center gap-1.5">
          <Route className="h-3.5 w-3.5 shrink-0" aria-hidden />
          <span className="truncate">{prog?.mission_id ? `Mission ${prog.mission_id} · step ${(prog.step ?? 0) + 1}/${stepCount}` : "No mission"}</span>
          <span className={cn("ml-auto shrink-0 font-mono", battery !== undefined && battery < LOW_BATTERY_PCT && "font-semibold text-st-warning")}>
            {charging && <BatteryCharging className="mr-0.5 inline h-3.5 w-3.5" aria-hidden />}
            {battery !== undefined ? `${Math.round(battery)} %` : "–"}
            {eta && <span className="ml-1 text-subtle">· {charging ? `full in ${eta}` : eta}</span>}
          </span>
        </div>
        {prog?.mission_id && (
          <div className="h-1 overflow-hidden rounded-full bg-panel-2" aria-hidden>
            <div className="h-full rounded-full bg-gradient-to-r from-accent-2 to-accent transition-[width] duration-500" style={{ width: `${progress * 100}%` }} />
          </div>
        )}
        {stale && <span className="block text-st-offline">Last data {formatAge(agv.rx ? (now - agv.rx) / 1000 : null)}</span>}
      </div>
    </button>
  );
});
