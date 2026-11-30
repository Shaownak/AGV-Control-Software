import { Truck } from "lucide-react";

import { isStale, useTelemetry } from "../api/telemetry";
import { AgvCard } from "../components/AgvCard";
import { EmptyState, LoadingState } from "../components/ui/state";
import { AlarmDrawer } from "../components/AlarmDrawer";
import { ContextPanel } from "../components/ContextPanel";
import { useNow } from "../hooks";
import { FleetMap } from "../map/FleetMap";
import { useUi } from "../store";

export function FleetOverview() {
  const agvs = useTelemetry((s) => s.agvs);
  const config = useTelemetry((s) => s.config);
  const connection = useTelemetry((s) => s.connection);
  const selected = useUi((s) => s.selected);
  const select = useUi((s) => s.select);
  const now = useNow();
  const list = Object.values(agvs).sort((a, b) => a.agv_id - b.agv_id);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex min-h-0 grow gap-3 p-3">
        <aside className="flex w-72 shrink-0 flex-col gap-2 overflow-y-auto" aria-label="AGVs">
          {list.length === 0 &&
            (connection === "open" ? (
              <EmptyState
                icon={Truck}
                title="No AGVs seen yet."
                hint="AGVs appear here when they are switched on and reach the PC over the network (and are registered in Settings)."
              />
            ) : (
              <LoadingState label="Connecting to the backend…" />
            ))}
          {list.map((agv) => (
            <AgvCard
              key={agv.agv_id}
              agv={agv}
              stale={isStale(agv, config, now)}
              now={now}
              selected={agv.agv_id === selected}
              onSelect={select}
            />
          ))}
        </aside>
        <FleetMap className="min-w-0 grow" />
        <aside className="w-80 shrink-0" aria-label="Selected AGV">
          <ContextPanel />
        </aside>
      </div>
      <AlarmDrawer />
    </div>
  );
}
