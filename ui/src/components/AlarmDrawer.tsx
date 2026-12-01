import { ChevronDown, ChevronUp, CircleAlert, Info, OctagonX, TriangleAlert } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";

import { useAckAlarm, useAlarms } from "../api/queries";
import { useAgvRoster, useTelemetry } from "../api/telemetry";
import { Tabs } from "../design-system/Tabs";
import { MOTION } from "../design-system/tokens";
import { cn } from "../lib/utils";
import { useUi } from "../store";
import { useViewport } from "../lib/useViewport";
import { Button } from "./ui/button";
import { EmptyState, queryState } from "./ui/state";

const SEVERITY = {
  critical: { icon: OctagonX, cls: "text-st-fault", row: "bg-[#ef4444]/[0.06]" },
  error: { icon: CircleAlert, cls: "text-st-fault", row: "" },
  warning: { icon: TriangleAlert, cls: "text-st-warning", row: "" },
  info: { icon: Info, cls: "text-st-idle", row: "" },
} as const;

function time(ts: number): string {
  return new Date(ts * 1000).toLocaleTimeString();
}

/** Alarms and events drawer at the bottom of the Fleet screen: collapsible, severity colouring, acknowledge. */
export function AlarmDrawer() {
  const open = useUi((s) => s.drawerOpen);
  const setOpen = useUi((s) => s.setDrawer);
  const [tab, setTab] = useState<"alarms" | "events">("alarms");
  // Laptop screens keep the drawer to ~16 % of the height so the map keeps the room.
  const { h } = useViewport();
  const drawerH = Math.round(Math.max(96, Math.min(164, h * 0.16)));
  const alarms = useAlarms(true);
  const ack = useAckAlarm();
  const events = useTelemetry((s) => s.events);
  const roster = useAgvRoster();
  const list = alarms.data ?? [];
  const unacked = list.filter((a) => !a.acked_by).length;
  const name = (id: number) => roster.find((a) => a.agv_id === id)?.name ?? `AGV ${id}`;

  return (
    <section className="glass-1 mx-3 mb-3 flex shrink-0 flex-col overflow-hidden rounded-xl" aria-label="Alarms and events">
      <div className="flex h-11 items-center gap-3 px-3">
        <button type="button" onClick={() => setOpen(!open)} className="flex h-10 items-center gap-1.5 rounded-md px-2 text-sm font-semibold hover:bg-panel-2" aria-expanded={open}>
          {open ? <ChevronDown className="h-4 w-4" /> : <ChevronUp className="h-4 w-4" />}
          Alarms
        </button>
        <span className={cn("rounded-md border border-border bg-panel-2 px-2 py-0.5 text-xs font-medium", list.length ? "text-st-fault" : "text-muted")}>
          {list.length} active{unacked ? `, ${unacked} unacknowledged` : ""}
        </span>
        <div className="ml-auto">
          <Tabs
            size="sm"
            label="Drawer content"
            value={tab}
            onChange={(t) => {
              setTab(t);
              setOpen(true);
            }}
            items={[
              { id: "alarms", label: "Active alarms" },
              { id: "events", label: "Events" },
            ]}
          />
        </div>
      </div>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            key="body"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: drawerH, opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: MOTION.base, ease: MOTION.ease }}
            className="overflow-y-auto border-t border-border px-3 pb-2"
          >
            {tab === "alarms" ? (
              (queryState(alarms, {
                what: "the alarms",
                isEmpty: (d) => d.length === 0,
                empty: <EmptyState illustration="clear" title="No active alarms." hint="All AGVs report healthy." className="py-2" />,
              }) ?? (
                <table className="w-full text-sm">
                  <thead className="sr-only">
                    <tr>
                      <th>Severity</th>
                      <th>Raised</th>
                      <th>AGV</th>
                      <th>Alarm</th>
                      <th>Acknowledge</th>
                    </tr>
                  </thead>
                  <tbody>
                    {list.map((a) => {
                      const sev = (SEVERITY as Record<string, (typeof SEVERITY)[keyof typeof SEVERITY] | undefined>)[a.severity] ?? SEVERITY.info;
                      const Icon = sev.icon;
                      return (
                        <tr key={a.id} className={cn("border-b border-border/60 align-top", sev.row, a.acked_by && "opacity-70")}>
                          <td className="relative py-2 pl-3 pr-2">
                            <Icon className={cn("h-4 w-4", sev.cls)} aria-label={a.severity} />
                          </td>
                          <td className="whitespace-nowrap py-2 pr-3 font-mono text-xs text-muted">{time(a.raised_at)}</td>
                          <td className="whitespace-nowrap py-2 pr-3 font-semibold">{name(a.agv_id)}</td>
                          <td className="py-2 pr-3">
                            <span className="mr-1.5 rounded bg-panel-2 px-1.5 py-0.5 font-mono text-xs text-muted">{a.code}</span>
                            {a.message}
                            {a.suggested_fix && <div className="mt-0.5 text-xs text-muted">Fix: {a.suggested_fix}</div>}
                          </td>
                          <td className="py-1.5 text-right">
                            {a.acked_by ? (
                              <span className="text-xs text-muted">ack: {a.acked_by}</span>
                            ) : (
                              <Button size="sm" onClick={() => ack.mutate(a.id)} disabled={ack.isPending}>
                                Acknowledge
                              </Button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              ))
            ) : (
              <ul className="space-y-0.5 py-1 text-sm">
                {events.length === 0 && (
                  <li>
                    <EmptyState title="No events yet." hint="State changes, commands and link changes appear here as they happen." className="py-2" />
                  </li>
                )}
                {events.map((e, i) => (
                  <li key={`${e.stamp ?? 0}-${i}`} className="flex gap-3 rounded-md px-1 py-0.5 hover:bg-panel-2/60">
                    <span className="font-mono text-xs leading-5 text-muted">{time(e.stamp ?? 0)}</span>
                    <span className="font-medium">{name(e.agv_id)}</span>
                    <span className="rounded bg-panel-2 px-1.5 font-mono text-xs leading-5 text-muted">{e.kind}</span>
                    <span className="truncate">{e.message}</span>
                    {e.user && <span className="text-xs text-muted">({e.user})</span>}
                  </li>
                ))}
              </ul>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  );
}
