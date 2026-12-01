import { cn } from "../lib/utils";
import { TONE_CLASS, type StatusLook } from "../status";

/** Status chip: colour + icon + label (colour-blind safe) on a neutral, hairline-bordered chip. Faults pulse softly. */
export function StatusChip({ look, className, size = "md", pulse }: {
  look: StatusLook;
  className?: string;
  size?: "sm" | "md" | "lg";
  pulse?: boolean;
}) {
  const Icon = look.icon;
  const tone = TONE_CLASS[look.tone];
  const live = pulse ?? look.tone === "fault";
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center gap-1.5 rounded-md border border-border bg-panel-2 font-medium",
        size === "sm" && "h-6 px-2 text-xs",
        size === "md" && "h-7 px-2 text-xs",
        size === "lg" && "h-9 px-3 text-sm",
        tone.text,
        className,
      )}
      data-tone={look.tone}
    >
      <span className={cn("h-1.5 w-1.5 shrink-0 rounded-full bg-current", live && "animate-pulse")} aria-hidden />
      <Icon className={size === "lg" ? "h-4 w-4" : "h-3.5 w-3.5"} aria-hidden />
      {look.label}
    </span>
  );
}
