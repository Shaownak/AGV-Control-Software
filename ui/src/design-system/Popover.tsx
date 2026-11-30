import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef, type ReactNode } from "react";

import { cn } from "../lib/utils";
import { MOTION } from "./tokens";

/** Light-weight anchored popover (menus in the command bar). Closes on outside click and Esc. */
export function Popover({ open, onClose, children, className, label, align = "right" }: {
  open: boolean;
  onClose: () => void;
  children: ReactNode;
  className?: string;
  label: string;
  align?: "left" | "right";
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      const host = ref.current?.parentElement;
      if (host && !host.contains(e.target as Node)) onClose();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("pointerdown", onDown);
    window.addEventListener("keydown", onKey, true);
    return () => {
      window.removeEventListener("pointerdown", onDown);
      window.removeEventListener("keydown", onKey, true);
    };
  }, [open, onClose]);
  return (
    <AnimatePresence>
      {open && (
        <motion.div
          ref={ref}
          role="menu"
          aria-label={label}
          initial={{ opacity: 0, y: -6, scale: 0.98 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: -4, scale: 0.98, transition: { duration: MOTION.fast } }}
          transition={{ duration: MOTION.base, ease: MOTION.ease }}
          className={cn("glass-3 absolute top-[calc(100%+8px)] z-50 rounded-xl p-2", align === "right" ? "right-0" : "left-0", className)}
        >
          {children}
        </motion.div>
      )}
    </AnimatePresence>
  );
}
