import { Copy, Minus, Square, X } from "lucide-react";
import { useEffect, useState } from "react";

import { useTelemetry } from "../api/telemetry";
import { BRANDING } from "../branding";
import { BrandMark } from "./BrandMark";
import { cn } from "../lib/utils";
import { isTauri, windowAction, windowEffect } from "../native";

/** Connection pill: backend link + AGVs online. Shared by the title bar and the login screen. */
export function ConnectionPill({ className }: { className?: string }) {
  const connection = useTelemetry((s) => s.connection);
  const total = useTelemetry((s) => Object.keys(s.agvs).length);
  const online = useTelemetry((s) => Object.values(s.agvs).filter((a) => a.online).length);
  const ok = connection === "open";
  const label = ok ? `Live · ${online}/${total} AGVs` : connection === "connecting" ? "Connecting…" : connection === "idle" ? "Not signed in" : "Backend offline";
  return (
    <span
      className={cn(
        "no-drag inline-flex h-7 items-center gap-2 rounded-md border border-border bg-panel px-2.5 text-xs font-medium",
        ok ? "text-st-running" : connection === "closed" ? "text-st-fault" : "text-muted",
        className,
      )}
      title="Backend connection"
      data-testid="connection-pill"
    >
      <span className="relative flex h-2 w-2" aria-hidden>
        <span className="relative inline-flex h-2 w-2 rounded-full bg-current" />
      </span>
      {label}
    </span>
  );
}

/** Custom title bar of the frameless window: drag region, app mark, site, connection, window controls. In a
 * browser it is the app header without window controls. */
export function TitleBar() {
  const desktop = isTauri();
  const [maximized, setMaximized] = useState(false);
  useEffect(() => {
    if (!desktop) return;
    void windowEffect().then((fx) => document.documentElement.classList.toggle("vibrant", fx !== "none"));
  }, [desktop]);
  return (
    <div className="drag-region relative z-30 flex h-10 shrink-0 items-center gap-3 border-b border-border bg-bg pl-3" data-tauri-drag-region>
      <BrandMark className="h-[18px] w-[18px] text-fg" />
      <span className="text-[13px] font-semibold tracking-tight" data-tauri-drag-region>
        {BRANDING.productName}
      </span>
      <span className="text-subtle" aria-hidden>/</span>
      <span className="text-[13px] text-muted" data-tauri-drag-region>
        Site: {BRANDING.siteName}
      </span>
      <div className="grow" data-tauri-drag-region />
      <ConnectionPill className={desktop ? "" : "mr-3"} />
      {desktop && (
        <div className="no-drag ml-2 flex h-full">
          <button type="button" className="flex h-full w-12 items-center justify-center text-muted hover:bg-panel-2 hover:text-fg" aria-label="Minimize" onClick={() => void windowAction("minimize")}>
            <Minus className="h-4 w-4" aria-hidden />
          </button>
          <button
            type="button"
            className="flex h-full w-12 items-center justify-center text-muted hover:bg-panel-2 hover:text-fg"
            aria-label={maximized ? "Restore" : "Maximize"}
            onClick={() => {
              setMaximized((m) => !m);
              void windowAction("maximize");
            }}
          >
            {maximized ? <Copy className="h-3.5 w-3.5" aria-hidden /> : <Square className="h-3.5 w-3.5" aria-hidden />}
          </button>
          <button type="button" className="flex h-full w-12 items-center justify-center text-muted hover:bg-[#e81123] hover:text-white" aria-label="Close window" onClick={() => void windowAction("close")}>
            <X className="h-4 w-4" aria-hidden />
          </button>
        </div>
      )}
    </div>
  );
}
