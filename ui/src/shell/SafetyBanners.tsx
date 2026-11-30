// Safety banners (UI.2): always under the command bar, above the content, never hidden by animations, modals or the
// splash. 1) Critical alarms pulse and sound until acknowledged. 2) Latched E-stops stay until released.
// 3) The backend link banner (ConnectionBanner).
import { BellRing, OctagonX } from "lucide-react";
import { useEffect } from "react";

import { useAckAlarm, useAlarms } from "../api/queries";
import { useTelemetry } from "../api/telemetry";
import { ConnectionBanner } from "../components/ConnectionBanner";
import { sound } from "../sound/engine";
import { useUi } from "../store";

/** Names of AGVs whose E-stop is latched (state ESTOP or the latch flag), sorted by id. Pure, for tests. */
export function estopAgvs(agvs: ReturnType<typeof useTelemetry.getState>["agvs"]): { id: number; name: string }[] {
  return Object.values(agvs)
    .filter((a) => a.online && (a.status?.state === "ESTOP" || a.status?.estop_latched === true))
    .sort((a, b) => a.agv_id - b.agv_id)
    .map((a) => ({ id: a.agv_id, name: a.name }));
}

function EstopBanner() {
  // A string key keeps this from re-rendering on every status message.
  const key = useTelemetry((s) => estopAgvs(s.agvs).map((a) => `${a.id}:${a.name}`).join("|"));
  const select = useUi((s) => s.select);
  const setScreen = useUi((s) => s.setScreen);
  if (!key) return null;
  const list = key.split("|").map((k) => {
    const [id, name] = k.split(":");
    return { id: Number(id), name: name ?? `AGV ${id}` };
  });
  return (
    <div role="alert" className="relative z-[55] flex items-center gap-3 border-b border-[#ef4444]/60 bg-[#7f1d1d]/80 px-4 py-2 text-sm text-white backdrop-blur" data-testid="estop-banner">
      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-[#ef4444] shadow-[0_0_16px_#ef4444]">
        <OctagonX className="h-4 w-4" aria-hidden />
      </span>
      <span>
        <strong>E-stop latched</strong> on {list.length === 1 ? "" : `${list.length} AGVs: `}
      </span>
      <span className="flex flex-wrap gap-1.5">
        {list.map((a) => (
          <button
            key={a.id}
            type="button"
            className="rounded-md border border-white/30 bg-white/10 px-2 py-0.5 font-mono text-xs font-semibold hover:bg-white/20"
            onClick={() => {
              select(a.id);
              setScreen("fleet");
            }}
          >
            {a.name}
          </button>
        ))}
      </span>
      <span className="ml-auto hidden text-white/80 lg:inline">Fix the cause, then an engineer releases it from the AGV panel. The AGV never resumes by itself.</span>
    </div>
  );
}

function CriticalAlarmBanner() {
  const alarms = useAlarms(true);
  const ack = useAckAlarm();
  const names = useTelemetry((s) => s.agvs);
  const unacked = (alarms.data ?? []).filter((a) => a.severity === "critical" && !a.acked_by);
  const on = unacked.length > 0;
  useEffect(() => {
    sound.setCritical(on);
    return () => sound.setCritical(false);
  }, [on]);
  if (!on) return null;
  const first = unacked[0];
  if (!first) return null;
  return (
    <div role="alert" className="relative z-[55] flex items-center gap-3 border-b border-[#ef4444] bg-[#450a0a]/90 px-4 py-2 text-sm text-white animate-alarm" data-testid="critical-banner">
      <BellRing className="h-5 w-5 shrink-0 text-[#fca5a5] motion-safe:animate-[wiggle_1.2s_ease-in-out_infinite]" aria-hidden />
      <span className="font-semibold uppercase tracking-[0.08em] text-[#fca5a5]">Critical alarm</span>
      <span className="font-semibold">{names[first.agv_id]?.name ?? `AGV ${first.agv_id}`}</span>
      <span className="font-mono text-xs text-white/80">{first.code}</span>
      <span className="truncate">{first.message}</span>
      {unacked.length > 1 && <span className="rounded-full bg-white/15 px-2 text-xs">+{unacked.length - 1} more</span>}
      <button
        type="button"
        className="ml-auto h-9 shrink-0 rounded-md bg-white px-3 text-sm font-semibold text-[#7f1d1d] hover:bg-white/90"
        onClick={() => ack.mutate(first.id)}
        disabled={ack.isPending}
      >
        Acknowledge
      </button>
    </div>
  );
}

export function SafetyBanners() {
  return (
    <>
      <CriticalAlarmBanner />
      <EstopBanner />
      <ConnectionBanner />
    </>
  );
}
