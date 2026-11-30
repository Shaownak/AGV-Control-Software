import { motion } from "motion/react";

import { cn } from "../lib/utils";
import { MOTION } from "./tokens";

/** Animated on/off switch (role=switch). */
export function Switch({ checked, onChange, label, disabled, className, showLabel = false }: {
  checked: boolean;
  onChange: (on: boolean) => void;
  label: string;
  disabled?: boolean;
  className?: string;
  showLabel?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      data-sfx="tick"
      onClick={() => onChange(!checked)}
      className={cn("group inline-flex min-h-10 items-center gap-3 disabled:opacity-40", className)}
    >
      <span
        className={cn(
          "relative flex h-6 w-11 shrink-0 items-center rounded-full border p-0.5 transition-colors duration-200",
          checked ? "border-accent bg-accent/80 shadow-[0_0_14px_-2px_var(--fcs-accent-glow)]" : "border-border-strong bg-panel-2",
        )}
      >
        <motion.span className="h-[18px] w-[18px] rounded-full bg-white shadow" animate={{ x: checked ? 20 : 0 }} transition={MOTION.spring} />
      </span>
      {showLabel && <span className="text-left text-sm">{label}</span>}
    </button>
  );
}
