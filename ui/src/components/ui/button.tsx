import { cva, type VariantProps } from "class-variance-authority";
import type { ButtonHTMLAttributes } from "react";

import { cn } from "../../lib/utils";

// Large touch targets by default (min 40 px high); "lg" for the main safety controls.
const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 rounded-md font-medium transition-colors " +
    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-st-idle disabled:pointer-events-none disabled:opacity-40",
  {
    variants: {
      variant: {
        default: "bg-panel-2 text-fg border border-border hover:bg-border",
        primary: "bg-st-idle text-white hover:bg-st-idle/85",
        danger: "bg-st-fault text-white hover:bg-st-fault/85",
        warning: "bg-st-warning text-white hover:bg-st-warning/85 dark:text-black",
        success: "bg-st-running text-white hover:bg-st-running/85 dark:text-black",
        ghost: "text-fg hover:bg-panel-2",
      },
      size: {
        sm: "h-8 px-3 text-sm",
        md: "h-10 px-4 text-sm",
        lg: "h-12 px-5 text-base",
        icon: "h-10 w-10",
      },
    },
    defaultVariants: { variant: "default", size: "md" },
  },
);

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement>, VariantProps<typeof buttonVariants> {}

export function Button({ className, variant, size, type = "button", ...props }: ButtonProps) {
  return <button type={type} className={cn(buttonVariants({ variant, size }), className)} {...props} />;
}
