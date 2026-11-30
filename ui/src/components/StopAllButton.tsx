import { OctagonX } from "lucide-react";
import { useRef, useState } from "react";

import { ApiError } from "../api/client";
import { stopAll } from "../api/queries";
import { cn } from "../lib/utils";
import { sfx } from "../sound/engine";
import { toast } from "../store";

/** Always visible in the command bar, above every overlay. No confirmation: stopping is always the safe direction.
 * The request goes out first, synchronously in the click handler; sound and the ripple follow it. */
export function StopAllButton({ compact = false }: { compact?: boolean }) {
  const [busy, setBusy] = useState(false);
  const [pulse, setPulse] = useState(0);
  const inFlight = useRef(false);
  const onClick = () => {
    if (inFlight.current) return;
    inFlight.current = true;
    const req = stopAll(); // sent before any state change, animation or sound
    setBusy(true);
    setPulse((p) => p + 1);
    sfx("stopAll");
    void req
      .then(() => toast.ok("STOP ALL sent: every AGV is soft E-stopped (latched)."))
      .catch((err: unknown) => toast.error(`STOP ALL failed: ${err instanceof ApiError ? err.detail : String(err)}. Use the hardware E-stops.`))
      .finally(() => {
        inFlight.current = false;
        setBusy(false);
      });
  };
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label="Stop all AGVs"
      aria-busy={busy}
      data-testid="stop-all"
      className={cn(
        "no-drag pointer-events-auto relative z-[100] inline-flex shrink-0 items-center gap-2 overflow-hidden rounded-lg font-bold tracking-[0.08em] text-white",
        "bg-gradient-to-b from-[#f04444] to-[#c81e1e] shadow-[0_0_0_1px_rgb(255_255_255/0.14)_inset,0_0_0_1px_#7f1d1d,0_8px_24px_-6px_rgb(239_68_68/0.7)]",
        "transition-[transform,filter] duration-100 hover:brightness-110 active:scale-[0.96]",
        compact ? "h-10 px-4 text-sm" : "h-11 px-5 text-base",
      )}
    >
      {pulse > 0 && <span key={pulse} className="fcs-stop-ripple pointer-events-none absolute inset-0 rounded-lg" aria-hidden />}
      <OctagonX className={compact ? "h-5 w-5" : "h-6 w-6"} aria-hidden />
      STOP ALL
    </button>
  );
}
