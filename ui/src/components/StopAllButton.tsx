import { OctagonX } from "lucide-react";
import { useState } from "react";

import { ApiError } from "../api/client";
import { stopAll } from "../api/queries";
import { toast } from "../store";
import { Button } from "./ui/button";

/** Always visible in the top bar. No confirmation: stopping is always the safe direction. */
export function StopAllButton() {
  const [busy, setBusy] = useState(false);
  const onClick = async () => {
    setBusy(true);
    try {
      await stopAll();
      toast.ok("STOP ALL sent: every AGV is soft E-stopped (latched).");
    } catch (err) {
      toast.error(`STOP ALL failed: ${err instanceof ApiError ? err.detail : String(err)}. Use the hardware E-stops.`);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Button variant="danger" size="lg" className="px-6 text-lg font-bold tracking-wide" onClick={() => void onClick()} disabled={busy} aria-label="Stop all AGVs">
      <OctagonX className="h-6 w-6" aria-hidden />
      STOP ALL
    </Button>
  );
}
