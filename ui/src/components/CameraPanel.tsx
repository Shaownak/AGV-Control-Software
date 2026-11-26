import { Eye, EyeOff, Loader2, Video, VideoOff, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { ApiError, api } from "../api/client";
import { useTelemetry } from "../api/telemetry";
import type { VideoAction, VideoReply } from "../api/types";
import { DETECTIONS_STALE_MS, boxColor, containRect, mapBox } from "../lib/overlay";
import { startWhepWhenReady, type WhepSession } from "../lib/whep";
import { useUi } from "../store";
import { Button } from "./ui/button";

/** The AGV stops a stream 15 s after the last keepalive; the panel renews it well before. */
export const KEEPALIVE_MS = 5000;

type Phase = { kind: "idle" } | { kind: "starting" } | { kind: "playing" } | { kind: "error"; message: string };

function video(agvId: number, camera: string, action: VideoAction): Promise<VideoReply> {
  return api<VideoReply>(`/agvs/${agvId}/video`, {
    method: "POST",
    body: { camera, action },
  });
}

function errorText(err: unknown): string {
  if (err instanceof ApiError) return err.detail;
  return err instanceof Error ? err.message : String(err);
}

/** Live camera of one AGV (WebRTC straight from the AGV's MediaMTX) with the AGV's detections drawn on top. */
export function CameraPanel({ agvId, cameras, online }: { agvId: number; cameras: string[]; online: boolean }) {
  const camera = useUi((s) => (s.camera?.agvId === agvId ? s.camera.name : null));
  const openCamera = useUi((s) => s.openCamera);
  const closeCamera = useUi((s) => s.closeCamera);
  const showDetections = useUi((s) => s.showDetections);
  const toggleDetections = useUi((s) => s.toggleDetections);
  // The phase belongs to one camera; when another camera opens it reads "starting" until its own start settles.
  const [state, setState] = useState<{ camera: string | null; phase: Phase }>({
    camera: null,
    phase: { kind: "idle" },
  });
  const phase: Phase = !camera ? { kind: "idle" } : state.camera === camera ? state.phase : { kind: "starting" };
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);

  // Start / keep alive / stop the stream while a camera is open.
  useEffect(() => {
    if (!camera) return;
    const run = { cancelled: false }; // set by the cleanup while the async start is in flight
    const cancelled = () => run.cancelled;
    const setPhase = (p: Phase) => setState({ camera, phase: p });
    const videoEl = videoRef.current;
    let session: WhepSession | null = null;
    let keepalive: ReturnType<typeof setInterval> | undefined;
    void (async () => {
      try {
        const reply = await video(agvId, camera, "start");
        if (cancelled()) return;
        if (!reply.ok || !reply.whep_url) throw new Error(reply.message || "the AGV has no video for this camera");
        session = await startWhepWhenReady(
          reply.whep_url,
          {
            onTrack: (stream) => {
              if (videoRef.current) videoRef.current.srcObject = stream;
            },
            onState: (state) => {
              if (state === "failed") setPhase({ kind: "error", message: "video connection lost" });
            },
          },
          undefined,
          undefined,
          cancelled,
        );
        if (cancelled()) {
          session.close();
          return;
        }
        setPhase({ kind: "playing" });
        keepalive = setInterval(() => void video(agvId, camera, "keepalive").catch(() => undefined), KEEPALIVE_MS);
      } catch (err) {
        if (!cancelled()) setPhase({ kind: "error", message: errorText(err) });
      }
    })();
    return () => {
      run.cancelled = true;
      clearInterval(keepalive);
      session?.close();
      if (videoEl) videoEl.srcObject = null;
      void video(agvId, camera, "stop").catch(() => undefined);
    };
  }, [agvId, camera]);

  // Draw detection boxes over the picture every animation frame (reads the store directly: no re-render per message).
  useEffect(() => {
    if (!camera || !showDetections) return;
    let raf = 0;
    const canvasEl = canvasRef.current;
    const draw = () => {
      raf = requestAnimationFrame(draw);
      const canvas = canvasRef.current;
      const el = videoRef.current;
      if (!canvas || !el) return;
      const w = el.clientWidth;
      const h = el.clientHeight;
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.clearRect(0, 0, w, h);
      const entry = useTelemetry.getState().detections[`${agvId}:${camera}`];
      if (!entry || Date.now() - entry.rx > DETECTIONS_STALE_MS) return;
      const picture = containRect(
        w,
        h,
        el.videoWidth || entry.msg.image_width,
        el.videoHeight || entry.msg.image_height,
      );
      ctx.font = "12px ui-monospace, monospace";
      ctx.lineWidth = 2;
      for (const d of entry.msg.detections ?? []) {
        const r = mapBox(d, entry.msg.image_width, entry.msg.image_height, picture);
        const color = boxColor(d.class_name);
        ctx.strokeStyle = color;
        ctx.strokeRect(r.x, r.y, r.w, r.h);
        const label = `${d.class_name} ${Math.round(d.score * 100)}%`;
        const tw = ctx.measureText(label).width + 6;
        ctx.fillStyle = color;
        ctx.fillRect(r.x, Math.max(0, r.y - 16), tw, 16);
        ctx.fillStyle = "#0b0f14";
        ctx.fillText(label, r.x + 3, Math.max(12, r.y - 4));
      }
    };
    draw();
    return () => {
      cancelAnimationFrame(raf);
      canvasEl?.getContext("2d")?.clearRect(0, 0, canvasEl.width, canvasEl.height);
    };
  }, [agvId, camera, showDetections]);

  if (cameras.length === 0) {
    return (
      <div className="flex aspect-video items-center justify-center rounded-md border border-dashed border-border text-xs text-muted">
        <VideoOff className="mr-1 h-4 w-4" aria-hidden /> No cameras reported by this AGV
      </div>
    );
  }

  return (
    <div className="space-y-2" data-testid="camera-panel">
      <div className="flex items-center gap-1">
        {cameras.map((c) => (
          <Button
            key={c}
            size="sm"
            variant={camera === c ? "primary" : "default"}
            disabled={!online}
            onClick={() => openCamera(agvId, c)}
            aria-pressed={camera === c}
          >
            <Video className="h-4 w-4" aria-hidden /> {c}
          </Button>
        ))}
        <span className="flex-1" />
        {camera && (
          <>
            <Button size="sm" variant="ghost" onClick={toggleDetections} title="Show / hide detections">
              {showDetections ? <Eye className="h-4 w-4" aria-hidden /> : <EyeOff className="h-4 w-4" aria-hidden />}
            </Button>
            <Button size="sm" variant="ghost" onClick={closeCamera} title="Close camera" aria-label="Close camera">
              <X className="h-4 w-4" aria-hidden />
            </Button>
          </>
        )}
      </div>
      {camera ? (
        <div className="relative aspect-video overflow-hidden rounded-md bg-black">
          <video ref={videoRef} className="h-full w-full object-contain" autoPlay muted playsInline />
          <canvas ref={canvasRef} className="pointer-events-none absolute inset-0 h-full w-full" />
          {phase.kind === "starting" && (
            <div className="absolute inset-0 flex items-center justify-center text-xs text-muted">
              <Loader2 className="mr-1 h-4 w-4 animate-spin" aria-hidden /> Connecting to {camera} camera…
            </div>
          )}
          {phase.kind === "error" && (
            <div className="absolute inset-0 flex items-center justify-center p-3 text-center text-xs text-red-400">
              {phase.message}
            </div>
          )}
        </div>
      ) : (
        <div className="flex aspect-video items-center justify-center rounded-md border border-dashed border-border text-xs text-muted">
          <Video className="mr-1 h-4 w-4" aria-hidden /> {online ? "Pick a camera to watch it live" : "AGV offline"}
        </div>
      )}
    </div>
  );
}
