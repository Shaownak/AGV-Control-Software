import { ChevronDown, ChevronUp, CircleAlert, CircleCheck, Info, OctagonX, TriangleAlert } from "lucide-react";
import { useState } from "react";

import { useAckAlarm, useAlarms } from "../api/queries";
import { useAgvRoster, useTelemetry } from "../api/telemetry";
import { cn } from "../lib/utils";
import { Button } from "./ui/button";
import { EmptyState, queryState } from "./ui/state";

const SEVERITY = {
  critical: { icon: OctagonX, cls: "text-st-fault" },
  error: { icon: CircleAlert, cls: "text-st-fault" },
  warning: { icon: TriangleAlert, cls: "text-st-warning" },
  info: { icon: Info, cls: "text-st-idle" },
} as const;

function time(ts: number): string {
  return new Date(ts * 1000).toLocaleTimeString();
}

export function AlarmDrawer() {
  const [open, setOpen] = useState(true);
  const [tab, setTab] = useState<"alarms" | "events">("alarms");
  const alarms = useAlarms(true);
  const ack = useAckAlarm();
  const events = useTelemetry((s) => s.events);
  const roster = useAgvRoster();
  const list = alarms.data ?? [];
  const unacked = list.filter((a) => !a.acked_by).length;
  const name = (id: number) => roster.find((a) => a.agv_id === id)?.name ?? `AGV ${id}`;

  return (
    <section className={cn("flex shrink-0 flex-col border-t border-border bg-panel", open ? "h-56" : "h-10")} aria-label="Alarms and events">
      <div className="flex h-10 items-center gap-2 px-3">
        <button type="button" onClick={() => setOpen(!open)} className="flex items-center gap-1 text-sm font-semibold" aria-expanded={open}>
          {open ? <ChevronDown className="h-4 w-4" /> : <ChevronUp className="h-4 w-4" />}
          Alarms
        </button>
        <span className={cn("rounded-full px-2 text-xs", list.length ? "bg-st-fault/20 text-st-fault" : "bg-panel-2 text-muted")}>
          {list.length} active{unacked ? `, ${unacked} unacknowledged` : ""}
        </span>
        <div className="ml-auto flex gap-1">
          {(["alarms", "events"] as const).map((t) => (
            <Button key={t} size="sm" variant={tab === t ? "primary" : "ghost"} onClick={() => { setTab(t); setOpen(true); }}>
              {t === "alarms" ? "Active alarms" : "Events"}
            </Button>
          ))}
        </div>
      </div>
      {open && (
        <div className="grow overflow-y-auto px-3 pb-2">
          {tab === "alarms" ? (
            (queryState(alarms, {
              what: "the alarms",
              isEmpty: (d) => d.length === 0,
              empty: <EmptyState icon={CircleCheck} title="No active alarms." className="py-2" />,
            }) ?? (

              <table className="w-full text-sm">
                <tbody>
                  {list.map((a) => {
                    const sev = (SEVERITY as Record<string, (typeof SEVERITY)[keyof typeof SEVERITY] | undefined>)[a.severity] ?? SEVERITY.info;
                    const Icon = sev.icon;
                    return (
                      <tr key={a.id} className="border-b border-border/60 align-top">
                        <td className="py-1.5 pr-2"><Icon className={cn("h-4 w-4", sev.cls)} aria-label={a.severity} /></td>
                        <td className="whitespace-nowrap py-1.5 pr-3 font-mono text-xs text-muted">{time(a.raised_at)}</td>
                        <td className="whitespace-nowrap py-1.5 pr-3 font-medium">{name(a.agv_id)}</td>
                        <td className="py-1.5 pr-3">
                          <span className="font-mono text-xs text-muted">{a.code}</span> {a.message}
                          {a.suggested_fix && <div className="text-xs text-muted">Fix: {a.suggested_fix}</div>}
                        </td>
                        <td className="py-1.5 text-right">
                          {a.acked_by ? (
                            <span className="text-xs text-muted">ack: {a.acked_by}</span>
                          ) : (
                            <Button size="sm" onClick={() => ack.mutate(a.id)} disabled={ack.isPending}>Acknowledge</Button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            ))
          ) : (
            <ul className="space-y-0.5 text-sm">
              {events.length === 0 && (
                <li>
                  <EmptyState title="No events yet." hint="State changes, commands and link changes appear here as they happen." className="py-2" />
                </li>
              )}
              {events.map((e, i) => (
                <li key={`${e.stamp ?? 0}-${i}`} className="flex gap-3">
                  <span className="font-mono text-xs text-muted">{time(e.stamp ?? 0)}</span>
                  <span className="font-medium">{name(e.agv_id)}</span>
                  <span className="text-muted">{e.kind}</span>
                  <span className="truncate">{e.message}</span>
                  {e.user && <span className="text-xs text-muted">({e.user})</span>}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
