import type { HTMLAttributes } from "react";

import { cn } from "../lib/utils";

export type Elevation = 1 | 2 | 3;
const GLASS: Record<Elevation, string> = { 1: "glass-1", 2: "glass-2", 3: "glass-3" };

/** Glass panel. Elevation 1 = page panels, 2 = floating tools / raised items, 3 = overlays and dialogs. */
export function Card({ className, elevation = 1, ...props }: HTMLAttributes<HTMLDivElement> & { elevation?: Elevation }) {
  return <div className={cn("rounded-xl", GLASS[elevation], className)} {...props} />;
}

export const Panel = Card;

export function CardHeader({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("flex min-h-11 items-center justify-between gap-2 px-4 pt-3", className)} {...props} />;
}

export function CardTitle({ className, ...props }: HTMLAttributes<HTMLHeadingElement>) {
  // h2: every screen has an h1 (App, visually hidden), so card titles are the next level (P4.4 heading order).
  return <h2 className={cn("text-xs font-semibold uppercase tracking-[0.08em] text-muted", className)} {...props} />;
}

export function CardContent({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("p-4", className)} {...props} />;
}

/** A thin 1 px divider. */
export function Divider({ className }: { className?: string }) {
  return <div role="separator" className={cn("h-px w-full bg-border", className)} />;
}
