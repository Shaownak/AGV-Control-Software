import { useEffect, useState } from "react";

import { ApiError } from "./api/client";
import { sendCommand, type CommandArgs } from "./api/queries";
import { toast } from "./store";

/** Re-render every `ms` (for "x s ago" and stale indicators). */
export function useNow(ms = 500): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}

/** Send an AGV command and report the outcome as a toast. Resolves to whether the AGV accepted it. */
export async function runCommand(args: CommandArgs, okText?: string): Promise<boolean> {
  try {
    const reply = await sendCommand(args);
    if (reply.ok) {
      if (okText) toast.ok(okText);
      return true;
    }
    toast.error(`AGV ${args.agvId}: ${args.command} rejected: ${reply.message}`);
  } catch (err) {
    toast.error(`AGV ${args.agvId}: ${args.command} failed: ${err instanceof ApiError ? err.detail : String(err)}`);
  }
  return false;
}
