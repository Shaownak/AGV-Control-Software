import { cva, type VariantProps } from "class-variance-authority";
import type { ButtonHTMLAttributes } from "react";

import { cn } from "../lib/utils";

// Press feedback is pure CSS (active scale), so a click is never delayed by an animation. Touch targets: md 40 px,
// lg 48 px (operator actions); sm 36 px for dense editor controls only.
export const buttonVariants = cva(
  "relative inline-flex select-none items-center justify-center gap-2 whitespace-nowrap rounded-md font-medium " +
    "transition-[background-color,border-color,box-shadow,transform,color,filter] duration-150 ease-out " +
    "active:scale-[0.97] disabled:pointer-events-none disabled:opacity-40 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        default:
          "border border-border-strong bg-panel-2 text-fg shadow-[inset_0_1px_0_var(--fcs-highlight)] hover:border-accent/50 hover:bg-panel-3",
        primary:
          "bg-accent text-accent-fg shadow-[0_0_0_1px_color-mix(in_srgb,var(--fcs-accent)_60%,transparent),0_6px_20px_-8px_var(--fcs-accent-glow)] hover:brightness-110 hover:shadow-[0_0_0_1px_var(--fcs-accent),0_8px_28px_-6px_var(--fcs-accent-glow)]",
        danger: "bg-[#dc2626] text-white shadow-[0_6px_20px_-8px_rgb(239_68_68/0.6)] hover:bg-[#ef4444]",
        warning: "bg-[#d97706] text-black hover:bg-[#f59e0b]",
        success: "bg-[#16a34a] text-white hover:bg-[#22c55e] dark:text-black",
        ghost: "text-fg hover:bg-panel-2",
        outline: "border border-accent/60 text-accent-strong hover:bg-accent/10",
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
