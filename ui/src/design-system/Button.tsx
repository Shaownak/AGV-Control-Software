import { cva, type VariantProps } from "class-variance-authority";
import type { ButtonHTMLAttributes, CSSProperties } from "react";

import { cn } from "../lib/utils";

// Button system (UI.23). One machined material (see the btn-* utilities in index.css): an inner top highlight,
// a hairline border and a soft drop shadow; pressing sinks the button. One monochrome primary per view, neutral
// secondary buttons, graphite status actions with a coloured icon (pause / resume / soft E-stop), and solid red only for the hard safety
// actions (cockpit E-STOP, dangerous confirmations; STOP ALL has its own component). Feedback is pure CSS, so a
// click is never delayed. Touch targets: md 40 px, lg 44 px (operator actions); sm 36 px for dense editor controls.
export const buttonVariants = cva(
  "relative inline-flex select-none items-center justify-center gap-2 whitespace-nowrap rounded-[9px] font-medium tracking-[-0.011em] " +
    "transition-[background-color,border-color,color,box-shadow,filter,transform] duration-150 ease-out " +
    "disabled:pointer-events-none [&_svg]:shrink-0 " +
    // Disabled is neutral for every variant (a faded orange or red reads as a warning, not as "unavailable").
    "disabled:border-transparent! disabled:bg-fg/[0.04]! disabled:bg-none! disabled:text-subtle! disabled:shadow-none! disabled:filter-none! disabled:[&_svg]:text-subtle! disabled:[text-shadow:none]!",
  {
    variants: {
      variant: {
        default: "btn-secondary",
        primary: "btn-primary font-semibold",
        danger: "btn-tint [--tone:#ef4444] [--tone-text:var(--fcs-st-fault)] [--tint-fg:var(--fcs-st-fault)]",
        dangerSolid: "btn-solid-danger font-semibold",
        warning: "btn-tint [--tone:#f59e0b] [--tone-text:var(--fcs-st-warning)]",
        success: "btn-tint [--tone:#22c55e] [--tone-text:var(--fcs-st-running)]",
        // On / off and one-of-many choices (layers, views, presets): the graphite button, sunk and brighter when
        // aria-pressed is true. Never a white slab, so a pressed toggle cannot be mistaken for the primary action.
        toggle: "btn-toggle",
        ghost: "text-muted hover:bg-fg/[0.06] hover:text-fg active:bg-fg/[0.09]",
        outline: "border border-[var(--btn-border)] text-fg hover:border-[var(--btn-border-hover)] hover:bg-fg/[0.04]",
      },
      size: {
        sm: "h-9 px-3.5 text-[13px] [&_svg]:h-[15px] [&_svg]:w-[15px]",
        md: "h-10 px-4 text-[13.5px] [&_svg]:h-4 [&_svg]:w-4",
        lg: "h-11 px-5 text-sm [&_svg]:h-[18px] [&_svg]:w-[18px]",
        icon: "h-10 w-10 [&_svg]:h-[18px] [&_svg]:w-[18px]",
      },
    },
    defaultVariants: { variant: "default", size: "md" },
  },
);

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement>, VariantProps<typeof buttonVariants> {
  /** Plays the soft UI tick on press (default for filled, non-danger buttons). */
  sfx?: boolean;
}

export function Button({ className, variant, size, sfx, type = "button", ...props }: ButtonProps) {
  const tick = sfx ?? (variant !== "ghost" && variant !== "danger" && variant !== "dangerSolid");
  return <button type={type} data-sfx={tick ? "tick" : undefined} className={cn(buttonVariants({ variant, size }), className)} {...props} />;
}

/** A row of related buttons with consistent spacing (and an optional label above it). */
export function ButtonGroup({ label, children, className }: { label?: string; children: React.ReactNode; className?: string }) {
  return (
    <div className={className}>
      {label && <div className="mb-2 text-xs font-medium text-muted">{label}</div>}
      <div className="flex flex-wrap gap-2">{children}</div>
    </div>
  );
}

/** List-style action row (secondary actions inside a card): icon tile, label, optional hint, full width. */
export function ActionRow({ icon, label, hint, onClick, disabled, title, tone }: {
  icon: React.ReactNode;
  label: string;
  hint?: string;
  onClick: () => void;
  disabled?: boolean;
  title?: string;
  tone?: "fault" | "warning";
}) {
  const style: CSSProperties | undefined = tone ? { color: tone === "fault" ? "var(--fcs-st-fault)" : "var(--fcs-st-warning)" } : undefined;
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={title}
      data-sfx="tick"
      style={style}
      className="group flex h-12 w-full items-center gap-3 px-3 text-left text-[13.5px] font-medium text-fg transition-colors hover:bg-fg/[0.035] disabled:pointer-events-none disabled:text-subtle [&_svg]:h-4 [&_svg]:w-4 [&_svg]:shrink-0"
    >
      <span className="btn-secondary flex h-8 w-8 items-center justify-center rounded-lg text-muted group-hover:text-fg">{icon}</span>
      <span className="grow">{label}</span>
      {hint && <span className="text-xs font-normal text-subtle">{hint}</span>}
    </button>
  );
}
