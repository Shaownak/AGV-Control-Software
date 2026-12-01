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
          checked ? "border-accent bg-accent" : "border-border-strong bg-panel-3",
        )}
      >
        <motion.span
          className={cn("h-[18px] w-[18px] rounded-full shadow-[0_1px_2px_rgb(0_0_0/0.3)]", checked ? "bg-[var(--fcs-accent-fg)]" : "bg-white")}
          animate={{ x: checked ? 20 : 0 }}
          transition={MOTION.spring}
        />
      </span>
      {showLabel && <span className="text-left text-sm">{label}</span>}
    </button>
  );
}
