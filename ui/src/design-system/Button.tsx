import { cva, type VariantProps } from "class-variance-authority";
import type { ButtonHTMLAttributes } from "react";

import { cn } from "../lib/utils";

// Flat, machined buttons: solid fills, hairline borders, no gradients or glow. Press feedback is pure CSS (a slight
// scale), so a click is never delayed by an animation. Touch targets: md 40 px, lg 48 px (operator actions); sm 36 px
// for dense editor controls only.
export const buttonVariants = cva(
  "relative inline-flex select-none items-center justify-center gap-2 whitespace-nowrap rounded-md font-medium tracking-[-0.005em] " +
    "transition-[background-color,border-color,color,opacity,transform] duration-150 ease-out " +
    "active:scale-[0.98] disabled:pointer-events-none [&_svg]:shrink-0 " +
    // Disabled is neutral for every variant (a faded orange or red reads as a warning, not as "unavailable").
    "disabled:border disabled:border-border! disabled:bg-panel-2! disabled:text-subtle! disabled:opacity-70",
  {
    variants: {
      variant: {
        default: "border border-border-strong bg-panel-2 text-fg hover:border-fg/25 hover:bg-panel-3",
        primary: "bg-accent text-accent-fg hover:opacity-90",
        danger: "bg-[#dc2626] text-white hover:bg-[#c42020]",
        warning: "bg-[#e08a0b] text-[#1a1004] hover:bg-[#c97a08]",
        success: "bg-[#16a34a] text-white hover:bg-[#13893f]",
        ghost: "text-fg hover:bg-fg/[0.06]",
        outline: "border border-border-strong text-fg hover:bg-fg/[0.06]",
      },
      size: {
        sm: "h-9 px-3 text-[13px]",
        md: "h-10 px-4 text-sm",
        lg: "h-12 px-5 text-base",
        icon: "h-10 w-10",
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
  const tick = sfx ?? (variant !== "ghost" && variant !== "danger");
  return <button type={type} data-sfx={tick ? "tick" : undefined} className={cn(buttonVariants({ variant, size }), className)} {...props} />;
}
