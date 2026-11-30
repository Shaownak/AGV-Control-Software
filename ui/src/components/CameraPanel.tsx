import { Eye, EyeOff, Loader2, Maximize2, Minimize2, Video, VideoOff, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { ApiError, api } from "../api/client";
import { useTelemetry } from "../api/telemetry";
import type { VideoAction, VideoReply } from "../api/types";
import { cn } from "../lib/utils";
import { DETECTIONS_STALE_MS, boxColor, containRect, mapBox, type Rect } from "../lib/overlay";
import { startWhepWhenReady, type WhepSession } from "../lib/whep";
import { useUi } from "../store";
import { Button } from "./ui/button";

/** The AGV stops a stream 15 s after the last keepalive; the panel renews it well before. */
export const KEEPALIVE_MS = 5000;
/** Box smoothing between detection updates (1/s). */
const BOX_SMOOTH = 14;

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

/** Corner-bracket detection box with a class + confidence pill (drawn on a 2D canvas). */
export function drawDetection(ctx: CanvasRenderingContext2D, r: Rect, color: string, label: string): void {
  const c = Math.max(8, Math.min(r.w, r.h) * 0.22);
  ctx.fillStyle = `${color}1f`;
  ctx.fillRect(r.x, r.y, r.w, r.h);
  ctx.strokeStyle = color;
  ctx.lineWidth = 2.5;
  ctx.shadowColor = color;
  ctx.shadowBlur = 8;
  ctx.beginPath();
  for (const [x, y, dx, dy] of [
    [r.x, r.y, 1, 1],
    [r.x + r.w, r.y, -1, 1],
    [r.x, r.y + r.h, 1, -1],
    [r.x + r.w, r.y + r.h, -1, -1],
  ] as const) {
    ctx.moveTo(x + dx * c, y);
    ctx.lineTo(x, y);
    ctx.lineTo(x, y + dy * c);
  }
  ctx.stroke();
  ctx.shadowBlur = 0;
  ctx.font = "600 12px 'JetBrains Mono Variable', ui-monospace, monospace";
  const tw = ctx.measureText(label).width + 12;
  const ly = Math.max(0, r.y - 22);
  ctx.fillStyle = color;
  ctx.beginPath();
  ctx.roundRect(r.x, ly, tw, 18, 9);
  ctx.fill();
  ctx.fillStyle = "#0b0f14";
  ctx.fillText(label, r.x + 6, ly + 13);
}

/** One live camera of an AGV (WebRTC straight from the AGV's MediaMTX), with its detections drawn on top.
 * Starts the stream when mounted, keeps it alive and stops it when unmounted. */
export function CameraFeed({ agvId, camera, showDetections = true, className, onClose, onError, cinematic = false }: {
  agvId: number;
  camera: string;
  showDetections?: boolean;
  className?: string;
  onClose?: () => void;
  /** Called once when the stream cannot be played (e.g. the cockpit falls back to its 3D view). */
  onError?: (message: string) => void;
  cinematic?: boolean;
}) {
  const [phase, setPhase] = useState<Phase>({ kind: "starting" });
  const onErrorRef = useRef(onError);
  useEffect(() => {
    onErrorRef.current = onError;
  });
  useEffect(() => {
    if (phase.kind === "error") onErrorRef.current?.(phase.message);
  }, [phase]);
  const [full, setFull] = useState(false);
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const run = { cancelled: false }; // set by the cleanup while the async start is in flight
    const cancelled = () => run.cancelled;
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

  // Detection boxes every animation frame (reads the store directly: no re-render per message), smoothed.
  useEffect(() => {
    if (!showDetections) return;
    let raf = 0;
    let last = performance.now();
    const smooth = new Map<string, Rect>();
    const canvasEl = canvasRef.current;
    const draw = (t: number) => {
      raf = requestAnimationFrame(draw);
      const dt = Math.min(0.1, (t - last) / 1000);
      last = t;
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
      if (!entry || Date.now() - entry.rx > DETECTIONS_STALE_MS) {
        smooth.clear();
        return;
      }
      const picture = containRect(w, h, el.videoWidth || entry.msg.image_width, el.videoHeight || entry.msg.image_height);
      const k = 1 - Math.exp(-dt * BOX_SMOOTH);
      const seen = new Set<string>();
      (entry.msg.detections ?? []).forEach((d, i) => {
        const target = mapBox(d, entry.msg.image_width, entry.msg.image_height, picture);
        const key = `${d.class_name}:${i}`;
        seen.add(key);
        const prev = smooth.get(key);
        const r = prev ? { x: prev.x + (target.x - prev.x) * k, y: prev.y + (target.y - prev.y) * k, w: prev.w + (target.w - prev.w) * k, h: prev.h + (target.h - prev.h) * k } : target;
        smooth.set(key, r);
        drawDetection(ctx, r, boxColor(d.class_name), `${d.class_name} ${Math.round(d.score * 100)}%`);
      });
      for (const k2 of smooth.keys()) if (!seen.has(k2)) smooth.delete(k2);
    };
    raf = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(raf);
      canvasEl?.getContext("2d")?.clearRect(0, 0, canvasEl.width, canvasEl.height);
    };
  }, [agvId, camera, showDetections]);

  return (
    <div
      className={cn(
        "group overflow-hidden bg-black",
        full ? "fixed inset-x-0 bottom-0 top-[6.5rem] z-50" : cn("relative aspect-video", cinematic ? "rounded-xl" : "rounded-lg"),
        className,
      )}
      data-testid={`camera-feed-${camera}`}
    >
      <video ref={videoRef} className="h-full w-full object-contain" autoPlay muted playsInline />
      <canvas ref={canvasRef} className="pointer-events-none absolute inset-0 h-full w-full" />
      {cinematic && <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_center,transparent_55%,rgb(0_0_0/0.55))]" aria-hidden />}
      <div className="absolute left-3 top-3 flex items-center gap-2 rounded-full bg-black/55 px-2.5 py-1 text-xs font-medium text-white backdrop-blur">
        <span className={cn("h-2 w-2 rounded-full", phase.kind === "playing" ? "animate-pulse bg-[#ef4444]" : "bg-white/40")} aria-hidden />
        {phase.kind === "playing" ? "LIVE" : "OFF AIR"} · {camera}
      </div>
      <div className="absolute right-2 top-2 flex gap-1 opacity-80 transition-opacity group-hover:opacity-100">
        <button type="button" className="flex h-9 w-9 items-center justify-center rounded-md bg-black/55 text-white backdrop-blur hover:bg-black/75" onClick={() => setFull((f) => !f)} aria-label={full ? "Exit full screen" : "Full screen"}>
          {full ? <Minimize2 className="h-4 w-4" aria-hidden /> : <Maximize2 className="h-4 w-4" aria-hidden />}
        </button>
        {onClose && (
          <button type="button" className="flex h-9 w-9 items-center justify-center rounded-md bg-black/55 text-white backdrop-blur hover:bg-black/75" onClick={onClose} aria-label="Close camera">
            <X className="h-4 w-4" aria-hidden />
          </button>
        )}
      </div>
      {phase.kind === "starting" && (
        <div className="absolute inset-0 flex items-center justify-center text-xs text-white/70">
          <Loader2 className="mr-1.5 h-4 w-4 animate-spin" aria-hidden /> Connecting to {camera} camera…
        </div>
      )}
      {phase.kind === "error" && (
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-1 p-3 text-center text-xs text-[#fca5a5]">
          <VideoOff className="h-6 w-6" aria-hidden />
          {phase.message}
        </div>
      )}
    </div>
  );
}

/** Camera picker + one live feed for the selected AGV (Fleet context panel, Manual Drive). */
export function CameraPanel({ agvId, cameras, online }: { agvId: number; cameras: string[]; online: boolean }) {
  const camera = useUi((s) => (s.camera?.agvId === agvId ? s.camera.name : null));
  const openCamera = useUi((s) => s.openCamera);
  const closeCamera = useUi((s) => s.closeCamera);
  const showDetections = useUi((s) => s.showDetections);
  const toggleDetections = useUi((s) => s.toggleDetections);

  if (cameras.length === 0) {
    return (
      <div className="flex aspect-video items-center justify-center rounded-lg border border-dashed border-border text-xs text-muted">
        <VideoOff className="mr-1 h-4 w-4" aria-hidden /> No cameras reported by this AGV
      </div>
    );
  }

  return (
    <div className="space-y-2" data-testid="camera-panel">
      <div className="flex items-center gap-1">
        {cameras.map((c) => (
          <Button key={c} size="sm" variant={camera === c ? "primary" : "default"} disabled={!online} onClick={() => openCamera(agvId, c)} aria-pressed={camera === c}>
            <Video className="h-4 w-4" aria-hidden /> {c}
          </Button>
        ))}
        <span className="flex-1" />
        {camera && (
          <>
            <Button size="sm" variant="ghost" onClick={toggleDetections} title="Show / hide detections" aria-label="Show or hide detections">
              {showDetections ? <Eye className="h-4 w-4" aria-hidden /> : <EyeOff className="h-4 w-4" aria-hidden />}
            </Button>
            <Button size="sm" variant="ghost" onClick={closeCamera} title="Close camera" aria-label="Close camera">
              <X className="h-4 w-4" aria-hidden />
            </Button>
          </>
        )}
      </div>
      {camera ? (
        <CameraFeed key={camera} agvId={agvId} camera={camera} showDetections={showDetections} />
      ) : (
        <div className="flex aspect-video items-center justify-center rounded-lg border border-dashed border-border text-xs text-muted">
          <Video className="mr-1 h-4 w-4" aria-hidden /> {online ? "Pick a camera to watch it live" : "AGV offline"}
        </div>
      )}
    </div>
  );
}
