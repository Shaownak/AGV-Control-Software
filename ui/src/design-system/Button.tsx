import { cva, type VariantProps } from "class-variance-authority";
import type { ButtonHTMLAttributes } from "react";

import { cn } from "../lib/utils";

// Button system (UI.19). One quiet language: a single monochrome primary per view, neutral secondary buttons with a
// hairline border and a 1 px shadow, and *tinted* status actions (pause, resume, soft E-stop: tone-coloured text on a
// faint tone fill, no border). Solid red is reserved for the hard safety actions (cockpit E-STOP, dangerous
// confirmations; STOP ALL has its own component). Press feedback is pure CSS, so a click is never delayed.
// Touch targets: md 40 px, lg 44 px (operator actions); sm 36 px for dense editor controls only.
export const buttonVariants = cva(
  "relative inline-flex select-none items-center justify-center gap-2 whitespace-nowrap rounded-md font-medium tracking-[-0.01em] " +
    "transition-[background-color,border-color,color,box-shadow,transform] duration-150 ease-out " +
    "active:translate-y-px disabled:pointer-events-none [&_svg]:shrink-0 [&_svg]:opacity-90 " +
    // Disabled is neutral for every variant (a faded orange or red reads as a warning, not as "unavailable").
    "disabled:border-transparent! disabled:bg-fg/[0.04]! disabled:text-subtle! disabled:shadow-none!",
  {
    variants: {
      variant: {
        default:
          "border border-border-strong bg-panel-2 text-fg shadow-[0_1px_1px_rgb(0_0_0/0.18)] hover:border-fg/20 hover:bg-panel-3",
        primary: "bg-accent text-accent-fg shadow-[0_1px_2px_rgb(0_0_0/0.25)] hover:bg-accent/90",
        danger: "bg-[#ef4444]/12 text-st-fault hover:bg-[#ef4444]/20",
        dangerSolid: "bg-[#dc2626] text-white shadow-[0_1px_2px_rgb(0_0_0/0.3)] hover:bg-[#c42020]",
        warning: "bg-[#f59e0b]/12 text-st-warning hover:bg-[#f59e0b]/20",
        success: "bg-[#22c55e]/12 text-st-running hover:bg-[#22c55e]/20",
        ghost: "text-muted hover:bg-fg/[0.06] hover:text-fg",
        outline: "border border-border-strong text-fg hover:bg-fg/[0.05]",
      },
      size: {
        sm: "h-9 px-3 text-[13px] [&_svg]:h-4 [&_svg]:w-4",
        md: "h-10 px-3.5 text-[13.5px] [&_svg]:h-4 [&_svg]:w-4",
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

/** List-style action row (secondary actions inside a card): icon, label, optional hint, full width. */
export function ActionRow({ icon, label, hint, onClick, disabled, title, tone }: {
  icon: React.ReactNode;
  label: string;
  hint?: string;
  onClick: () => void;
  disabled?: boolean;
  title?: string;
  tone?: "fault" | "warning";
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={title}
      data-sfx="tick"
      className={cn(
        "flex h-11 w-full items-center gap-3 px-3 text-left text-[13.5px] font-medium transition-colors hover:bg-fg/[0.04] disabled:pointer-events-none disabled:text-subtle [&_svg]:h-4 [&_svg]:w-4 [&_svg]:shrink-0",
        tone === "fault" ? "text-st-fault" : tone === "warning" ? "text-st-warning" : "text-fg",
      )}
    >
      <span className={cn("flex h-7 w-7 items-center justify-center rounded-md bg-fg/[0.05]", !tone && "text-muted")}>{icon}</span>
      <span className="grow">{label}</span>
      {hint && <span className="text-xs font-normal text-subtle">{hint}</span>}
    </button>
  );
}
