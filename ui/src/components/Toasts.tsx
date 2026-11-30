import { CircleAlert, CircleCheck, Info, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";

import { MOTION } from "../design-system/tokens";
import { cn } from "../lib/utils";
import { useToasts } from "../store";

const ICON = { info: Info, success: CircleCheck, error: CircleAlert };
const TONE = { info: "text-st-idle", success: "text-st-running", error: "text-st-fault" };
const BAR = { info: "bg-[#3b82f6]", success: "bg-[#22c55e]", error: "bg-[#ef4444]" };

/** Toasts stack elegantly (newest on top) and slide in. In the shell they live inside the content area, below the
 * command bar and the safety banners, so they never cover STOP ALL, a critical alarm or the cockpit's Exit. */
export function Toasts({ inline = false }: { inline?: boolean }) {
  const { toasts, dismiss } = useToasts();
  return (
    <div
      className={cn("pointer-events-none z-[45] flex w-96 max-w-[90vw] flex-col gap-2", inline ? "absolute right-4 top-20" : "fixed right-4 top-4")}
      role="status"
      aria-live="polite"
    >
      <AnimatePresence initial={false}>
        {[...toasts].reverse().map((t) => {
          const Icon = ICON[t.kind];
          return (
            <motion.div
              key={t.id}
              layout
              initial={{ opacity: 0, x: 24, scale: 0.98 }}
              animate={{ opacity: 1, x: 0, scale: 1 }}
              exit={{ opacity: 0, x: 24, transition: { duration: MOTION.fast } }}
              transition={MOTION.spring}
              className="glass-3 pointer-events-auto relative flex items-start gap-3 overflow-hidden rounded-xl p-3 pl-4 text-sm"
            >
              <span className={cn("absolute inset-y-0 left-0 w-1", BAR[t.kind])} aria-hidden />
              <Icon className={cn("mt-0.5 h-4 w-4 shrink-0", TONE[t.kind])} aria-hidden />
              <span className="grow leading-snug">{t.text}</span>
              <button type="button" aria-label="Dismiss" onClick={() => dismiss(t.id)} className="-m-1 rounded-md p-1 text-muted hover:bg-panel-2 hover:text-fg">
                <X className="h-4 w-4" />
              </button>
            </motion.div>
          );
        })}
      </AnimatePresence>
    </div>
  );
}
