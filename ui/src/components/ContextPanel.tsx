import { Gamepad2, OctagonX, Pause, Play, Power, PowerOff, ShieldCheck, Video } from "lucide-react";
import { useState } from "react";

import { useAuth } from "../api/auth";
import { isStale, useTelemetry } from "../api/telemetry";
import { runCommand, useNow } from "../hooks";
import { LIMITS } from "../lib/config";
import { statusLook } from "../status";
import { useUi } from "../store";
import { StatusBadge } from "./StatusBadge";
import { Button } from "./ui/button";
import { Card, CardContent, CardHeader } from "./ui/card";
import { ConfirmDialog } from "./ui/dialog";
import { Slider } from "./ui/slider";

const SPEED_MIN = 0.05;
const SPEED_STEP = 0.05;

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-2 text-sm">
      <span className="text-muted">{label}</span>
      <span className="font-mono">{value}</span>
    </div>
  );
}

export function ContextPanel() {
  const selected = useUi((s) => s.selected);
  const setScreen = useUi((s) => s.setScreen);
  const agv = useTelemetry((s) => (selected != null ? s.agvs[selected] : undefined));
  const config = useTelemetry((s) => s.config);
  const canRelease = useAuth((s) => s.can("engineer"));
  const now = useNow();
  const [confirmRelease, setConfirmRelease] = useState(false);
  const [speedDraft, setSpeedDraft] = useState<number | null>(null);

  if (selected == null || !agv) {
    return (
      <Card className="flex h-full items-center justify-center p-4 text-center text-sm text-muted">
        Select an AGV on the map or in the list.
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
  const cmd = (command: Parameters<typeof runCommand>[0]["command"], params?: Record<string, unknown>, okText?: string) =>
    void runCommand({ agvId: agv.agv_id, command, params }, okText);

  return (
    <Card className="flex h-full flex-col overflow-y-auto">
      <CardHeader>
        <span className="text-base font-semibold">{agv.name}</span>
        <StatusBadge look={look} />
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-1">
          <Row label="Speed" value={`${speed.toFixed(2)} m/s`} />
          <Row label="Speed limit" value={`${limit.toFixed(2)} m/s`} />
          <Row label="Motion" value={st?.motion_enabled ? "enabled" : "disabled"} />
          <Row label="Pose" value={st?.pose ? `${(st.pose.x ?? 0).toFixed(2)}, ${(st.pose.y ?? 0).toFixed(2)}` : "–"} />
          <Row label="Localization" value={st?.localization_score != null ? `${Math.round(st.localization_score * 100)} %` : "–"} />
          <Row label="Lane / node" value={`${st?.current_lane || "–"} / ${st?.current_node || "–"}`} />
        </div>

        <div className="grid grid-cols-2 gap-2">
          {paused ? (
            <Button variant="success" disabled={disabled || estop} onClick={() => cmd("resume")}>
              <Play className="h-4 w-4" aria-hidden /> Resume
            </Button>
          ) : (
            <Button variant="warning" disabled={disabled || st?.state !== "RUNNING_MISSION"} onClick={() => cmd("pause")}>
              <Pause className="h-4 w-4" aria-hidden /> Pause
            </Button>
          )}
          <Button variant="danger" disabled={disabled} onClick={() => cmd("soft_estop", {}, `${agv.name}: soft E-stop latched`)}>
            <OctagonX className="h-4 w-4" aria-hidden /> E-stop
          </Button>
          {st?.motion_enabled ? (
            <Button disabled={disabled} onClick={() => cmd("disable_motion")}>
              <PowerOff className="h-4 w-4" aria-hidden /> Disable motion
            </Button>
          ) : (
            <Button disabled={disabled || estop} onClick={() => cmd("enable_motion")}>
              <Power className="h-4 w-4" aria-hidden /> Enable motion
            </Button>
          )}
          <Button
            disabled={disabled || !estop || !canRelease}
            title={canRelease ? "Release the latched E-stop" : "Releasing an E-stop needs an engineer or admin"}
            onClick={() => setConfirmRelease(true)}
          >
            <ShieldCheck className="h-4 w-4" aria-hidden /> Release E-stop
          </Button>
        </div>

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

        <Button className="w-full" variant="primary" disabled={disabled} onClick={() => setScreen("drive")}>
          <Gamepad2 className="h-4 w-4" aria-hidden /> Manual drive
        </Button>

        <div className="flex aspect-video items-center justify-center rounded-md border border-dashed border-border text-xs text-muted">
          <Video className="mr-1 h-4 w-4" aria-hidden /> Camera (Phase 2)
        </div>
      </CardContent>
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
