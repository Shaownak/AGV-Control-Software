import { CircleAlert, CircleCheck, Info, X } from "lucide-react";

import { cn } from "../lib/utils";
import { useToasts } from "../store";

const ICON = { info: Info, success: CircleCheck, error: CircleAlert };
const TONE = { info: "border-st-idle/60", success: "border-st-running/60", error: "border-st-fault/70" };

export function Toasts() {
  const { toasts, dismiss } = useToasts();
  return (
    <div className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-96 max-w-[90vw] flex-col gap-2" role="status" aria-live="polite">
      {toasts.map((t) => {
        const Icon = ICON[t.kind];
        return (
          <div key={t.id} className={cn("pointer-events-auto flex items-start gap-2 rounded-md border bg-panel p-3 text-sm shadow-lg", TONE[t.kind])}>
            <Icon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
            <span className="grow">{t.text}</span>
            <button type="button" aria-label="Dismiss" onClick={() => dismiss(t.id)} className="text-muted hover:text-fg">
              <X className="h-4 w-4" />
            </button>
          </div>
        );
      })}
    </div>
  );
}
