import { isStale, useTelemetry } from "../api/telemetry";
import { AgvCard } from "../components/AgvCard";
import { AlarmDrawer } from "../components/AlarmDrawer";
import { ContextPanel } from "../components/ContextPanel";
import { useNow } from "../hooks";
import { FleetMap } from "../map/FleetMap";
import { useUi } from "../store";

export function FleetOverview() {
  const agvs = useTelemetry((s) => s.agvs);
  const config = useTelemetry((s) => s.config);
  const { selected, select } = useUi();
  const now = useNow();
  const list = Object.values(agvs).sort((a, b) => a.agv_id - b.agv_id);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex min-h-0 grow gap-3 p-3">
        <aside className="flex w-72 shrink-0 flex-col gap-2 overflow-y-auto" aria-label="AGVs">
          {list.length === 0 && <p className="p-4 text-center text-sm text-muted">No AGVs seen yet.</p>}
          {list.map((agv) => (
            <AgvCard
              key={agv.agv_id}
              agv={agv}
              stale={isStale(agv, config, now)}
              now={now}
              selected={agv.agv_id === selected}
              onSelect={() => select(agv.agv_id)}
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
