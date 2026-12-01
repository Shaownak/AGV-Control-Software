import { BatteryCharging, Compass, Eraser, ExternalLink, Gamepad2, OctagonX, Pause, Play, Power, PowerOff, ShieldCheck, Video, Zap } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";

import { useCan } from "../api/permissions";
import { useRouteGraphForMap } from "../api/queries";
import { isStale, useTelemetry } from "../api/telemetry";
import { ArcGauge, BatteryRing, SignalBars } from "../design-system/DataViz";
import { EmptyState } from "../design-system/State";
import { MOTION } from "../design-system/tokens";
import type { RouteGraph } from "../generated/fleet_api";
import { runCommand, useNow } from "../hooks";
import { LIMITS } from "../lib/config";
import { statusLook } from "../status";
import { useUi } from "../store";
import { AgvGlyph } from "./AgvGlyph";
import { CameraPanel } from "./CameraPanel";
import { StatusBadge } from "./StatusBadge";
import { ActionRow } from "../design-system/Button";
import { Button } from "./ui/button";
import { Card, CardContent } from "./ui/card";
import { ConfirmDialog } from "./ui/dialog";
import { Slider } from "./ui/slider";

const SPEED_MIN = 0.05;
const SPEED_STEP = 0.05;

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-2 text-sm">
      <span className="text-muted">{label}</span>
      <span className="font-mono tabular-nums">{value}</span>
    </div>
  );
}

/** Nearest charger (or dock) of the route graph to a pose; null without a graph. */
export function nearestCharger(graph: RouteGraph | undefined, x: number, y: number): string | null {
  const chargers = (graph?.nodes ?? []).filter((n) => n.type === "charger" || n.type === "dock");
  if (!chargers.length) return null;
  return chargers.reduce((best, n) => (Math.hypot(n.x - x, n.y - y) < Math.hypot(best.x - x, best.y - y) ? n : best)).id;
}

export function ContextPanel() {
  const selected = useUi((s) => s.selected);
  const setScreen = useUi((s) => s.setScreen);
  const agv = useTelemetry((s) => (selected != null ? s.agvs[selected] : undefined));
  const config = useTelemetry((s) => s.config);
  const canRelease = useCan("release_estop");
  const canClear = useCan("clear_faults");
  const canHome = useCan("home_steering");
  const now = useNow();
  const [confirmRelease, setConfirmRelease] = useState(false);
  const [speedDraft, setSpeedDraft] = useState<number | null>(null);
  const graph = useRouteGraphForMap(agv?.status?.map_id ?? null);

  if (selected == null || !agv) {
    return (
      <Card className="flex h-full items-center justify-center p-4">
        <EmptyState illustration="fleet" title="No AGV selected" hint="Click an AGV on the map or in the list to see its live state and quick actions here." />
      </Card>
    );
  }
  const st = agv.status;
  const stale = isStale(agv, config, now);
  const look = statusLook(st?.state, agv.online, stale);
  const v = st?.velocity;
  const speed = v ? Math.hypot(v.vx ?? 0, v.vy ?? 0) : 0;
  const limit = st?.speed_limit_m_s ?? LIMITS.maxSpeedMs;
  const estop = st?.state === "ESTOP" || (st?.estop_latched ?? false);
  const paused = st?.state === "PAUSED";
  const disabled = !agv.online;
  const charger = st?.pose ? nearestCharger(graph.data, st.pose.x ?? 0, st.pose.y ?? 0) : null;
  const cmd = (command: Parameters<typeof runCommand>[0]["command"], params?: Record<string, unknown>, okText?: string) =>
    void runCommand({ agvId: agv.agv_id, command, params }, okText);

  return (
    <Card className="flex h-full flex-col overflow-hidden">
      <AnimatePresence mode="popLayout" initial={false}>
        <motion.div
          key={agv.agv_id}
          className="flex min-h-0 grow flex-col overflow-y-auto"
          initial={{ opacity: 0, x: 24 }}
          animate={{ opacity: 1, x: 0 }}
          exit={{ opacity: 0, x: -12, transition: { duration: MOTION.fast } }}
          transition={{ duration: MOTION.base, ease: MOTION.ease }}
        >
          {/* Hero header */}
          <div className={estop ? "relative border-b border-[#ef4444]/40 bg-[#ef4444]/10 px-4 pb-3 pt-4" : "relative border-b border-border px-4 pb-3 pt-4"}>
            <div className="flex items-center gap-3">
              <AgvGlyph tone={look.tone} size={52} theta={st?.pose?.theta} steering={st?.steering_rad} />
              <div className="min-w-0 grow">
                <div className="flex items-center gap-2">
                  <span className="truncate text-heading font-semibold">{agv.name}</span>
                  <button
                    type="button"
                    className="rounded-md p-1 text-muted hover:bg-panel-2 hover:text-fg"
                    onClick={() => setScreen("agv")}
                    aria-label={`Open ${agv.name} detail`}
                    title="Open AGV detail"
                  >
                    <ExternalLink className="h-4 w-4" aria-hidden />
                  </button>
                </div>
                <div className="mt-1 flex items-center gap-2">
                  <StatusBadge look={look} />
                  <SignalBars rssi={st?.link?.rssi_dbm} wired={st?.link?.type === "wired"} online={agv.online} />
                </div>
              </div>
              <BatteryRing pct={st?.battery?.pct} charging={st?.battery?.charging ?? false} size={50} />
            </div>
          </div>

          <CardContent className="space-y-4">
            <div className="space-y-2">
              <div className="grid grid-cols-2 gap-2">
                {paused ? (
                  <Button variant="success" disabled={disabled || estop} onClick={() => cmd("resume")}>
                    <Play aria-hidden /> Resume
                  </Button>
                ) : (
                  <Button variant="warning" disabled={disabled || st?.state !== "RUNNING_MISSION"} onClick={() => cmd("pause")}>
                    <Pause aria-hidden /> Pause
                  </Button>
                )}
                <Button variant="danger" disabled={disabled} onClick={() => cmd("soft_estop", {}, `${agv.name}: soft E-stop latched`)}>
                  <OctagonX aria-hidden /> E-stop
                </Button>
              </div>
              <Button variant="primary" className="w-full" disabled={disabled} onClick={() => setScreen("drive")}>
                <Gamepad2 aria-hidden /> Manual drive
              </Button>
            </div>

            <div className="flex items-center justify-center">
              <ArcGauge value={speed} max={LIMITS.maxSpeedMs} limit={limit} unit="m/s" label="Speed" size={150} />
            </div>
            <div className="space-y-1.5 rounded-lg border border-border bg-panel-2/50 p-3">
              <Row label="Mode" value={st?.state === "MANUAL" ? "manual" : st?.mission?.mission_id ? `mission ${st.mission.mission_id}` : (st?.state.toLowerCase().replace("_", " ") ?? "–")} />
              <Row label="Motion" value={st?.motion_enabled ? "enabled" : "disabled"} />
              <Row label="Speed limit" value={`${limit.toFixed(2)} m/s`} />
              <Row label="Pose" value={st?.pose ? `${(st.pose.x ?? 0).toFixed(2)}, ${(st.pose.y ?? 0).toFixed(2)}` : "–"} />
              <Row label="Localization" value={st?.localization_score != null ? `${Math.round(st.localization_score * 100)} %` : "–"} />
              <Row label="Lane / node" value={`${st?.current_lane || "–"} / ${st?.current_node || "–"}`} />
            </div>

            <div className="overflow-hidden rounded-lg border border-border divide-y divide-border" role="group" aria-label="More actions">
              <ActionRow
                icon={<BatteryCharging aria-hidden />}
                label="Go to charger"
                hint={charger ?? "no charger"}
                disabled={disabled || estop || !charger}
                title={charger ? `Drive to the nearest charger (${charger})` : "No charger in this AGV's route graph"}
                onClick={() => charger && cmd("goto_node", { node_id: charger }, `${agv.name}: going to charger ${charger}`)}
              />
              {st?.motion_enabled ? (
                <ActionRow icon={<PowerOff aria-hidden />} label="Disable motion" disabled={disabled} onClick={() => cmd("disable_motion")} />
              ) : (
                <ActionRow icon={<Power aria-hidden />} label="Enable motion" disabled={disabled || estop} onClick={() => cmd("enable_motion")} />
              )}
              <ActionRow
                icon={<ShieldCheck aria-hidden />}
                label="Release E-stop"
                hint={canRelease ? "asks to confirm" : "engineer"}
                tone={estop && canRelease ? "fault" : undefined}
                disabled={disabled || !estop || !canRelease}
                title={canRelease ? "Release the latched E-stop" : "Releasing an E-stop needs an engineer or admin"}
                onClick={() => setConfirmRelease(true)}
              />
            </div>

            {(st?.state === "FAULT" || st?.state === "HOMING" || estop) && (
              <div className="space-y-2 rounded-lg border border-st-warning/40 bg-st-warning/5 p-3" data-testid="recovery">
                <p className="flex gap-2 text-xs leading-relaxed text-muted">
                  <Zap className="mt-0.5 h-3.5 w-3.5 shrink-0 text-st-warning" aria-hidden />
                  Recovery: fix the cause, then clear faults (bumper, Arduino link, heartbeat after a reboot) or release the
                  E-stop. Then enable motion and resume, or start the mission again: the AGV never resumes by itself.
                </p>
                <div className="grid grid-cols-2 gap-2">
                  <Button
                    disabled={disabled || !canClear}
                    title={canClear ? "Send a fault clear to the Arduino" : "Clearing faults needs an engineer or admin"}
                    onClick={() => cmd("clear_faults", {}, `${agv.name}: fault clear sent`)}
                  >
                    <Eraser className="h-4 w-4" aria-hidden /> Clear faults
                  </Button>
                  <Button
                    disabled={disabled || !canHome || estop}
                    title={canHome ? "Home both steering modules" : "Homing needs an engineer or admin"}
                    onClick={() => cmd("home_steering", {}, `${agv.name}: homing requested`)}
                  >
                    <Compass className="h-4 w-4" aria-hidden /> Home steering
                  </Button>
                </div>
              </div>
            )}
            <div>
              <div className="mb-1 flex justify-between text-sm">
                <span className="text-muted">Speed limit</span>
                <span className="font-mono">{(speedDraft ?? limit).toFixed(2)} m/s</span>
              </div>
              <Slider
                label="Speed limit"
                value={speedDraft ?? limit}
                min={SPEED_MIN}
                max={LIMITS.maxSpeedMs}
                step={SPEED_STEP}
                disabled={disabled}
                onChange={setSpeedDraft}
                onCommit={(val) => {
                  setSpeedDraft(null);
                  cmd("set_speed_limit", { speed_limit_m_s: val }, `${agv.name}: speed limit ${val.toFixed(2)} m/s`);
                }}
              />
            </div>

            <div>
              <div className="mb-2 flex items-center gap-1.5 text-xs font-medium text-muted">
                <Video className="h-3.5 w-3.5" aria-hidden /> Cameras
              </div>
              <CameraPanel agvId={selected} cameras={agv.info?.cameras ?? []} online={agv.online} />
            </div>
          </CardContent>
        </motion.div>
      </AnimatePresence>
      <ConfirmDialog
        open={confirmRelease}
        onOpenChange={setConfirmRelease}
        title={`Release E-stop on ${agv.name}?`}
        description={
          <>
            Make sure the area around the AGV is clear. The AGV will go to IDLE with motion disabled; it does not resume
            its mission by itself.
          </>
        }
        confirmLabel="Release E-stop"
        onConfirm={() => cmd("release_estop", {}, `${agv.name}: E-stop released`)}
      />
    </Card>
  );
}
