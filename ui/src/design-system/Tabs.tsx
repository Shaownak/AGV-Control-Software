import { motion } from "motion/react";
import { useId, type KeyboardEvent, type ReactNode } from "react";

import { cn } from "../lib/utils";
import { MOTION } from "./tokens";

export interface TabItem<T extends string> {
  id: T;
  label: ReactNode;
  icon?: ReactNode;
  disabled?: boolean;
  testId?: string;
}

/** Segmented tabs with an animated indicator (shared layout). Arrow keys move between tabs. */
export function Tabs<T extends string>({ items, value, onChange, label, className, size = "md" }: {
  items: TabItem<T>[];
  value: T;
  onChange: (id: T) => void;
  label: string;
  className?: string;
  size?: "sm" | "md";
}) {
  const group = useId();
  const onKey = (e: KeyboardEvent, idx: number) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    e.preventDefault();
    const enabled = items.filter((i) => !i.disabled);
    const pos = enabled.findIndex((i) => i.id === items[idx]?.id);
    const next = enabled[(pos + (e.key === "ArrowRight" ? 1 : enabled.length - 1)) % enabled.length];
    if (next) onChange(next.id);
  };
  return (
    <div role="tablist" aria-label={label} className={cn("inline-flex items-center gap-0.5 rounded-[10px] bg-fg/[0.05] p-[3px] shadow-[inset_0_1px_2px_rgb(0_0_0/0.18)]", className)}>
      {items.map((t, idx) => {
        const active = t.id === value;
        return (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={active}
            tabIndex={active ? 0 : -1}
            disabled={t.disabled}
            data-sfx="tick"
            data-testid={t.testId}
            onClick={() => onChange(t.id)}
            onKeyDown={(e) => onKey(e, idx)}
            className={cn(
              "relative flex items-center justify-center gap-1.5 whitespace-nowrap rounded-[7px] font-medium transition-colors disabled:opacity-40",
              size === "sm" ? "h-8 px-3 text-[13px]" : "h-9 px-3.5 text-sm",
              active ? "text-fg" : "text-muted hover:text-fg",
            )}
          >
            {active && (
              <motion.span
                layoutId={`tab-${group}`}
                className="btn-secondary absolute inset-0 rounded-[7px]"
                transition={MOTION.spring}
              />
            )}
            <span className="relative flex items-center gap-1.5">
              {t.icon}
              {t.label}
            </span>
          </button>
        );
      })}
    </div>
  );
}
