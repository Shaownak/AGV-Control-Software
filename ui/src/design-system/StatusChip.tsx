import { cn } from "../lib/utils";
import { TONE_CLASS, type StatusLook } from "../status";

/** Status chip: colour + icon + label (colour-blind safe). Live tones get a softly pulsing dot. */
export function StatusChip({ look, className, size = "md", pulse }: {
  look: StatusLook;
  className?: string;
  size?: "sm" | "md" | "lg";
  pulse?: boolean;
}) {
  const Icon = look.icon;
  const tone = TONE_CLASS[look.tone];
  const live = pulse ?? (look.tone === "running" || look.tone === "fault");
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center gap-1.5 rounded-full border font-semibold",
        size === "sm" && "h-6 px-2 text-xs",
        size === "md" && "h-7 px-2.5 text-xs",
        size === "lg" && "h-9 px-3.5 text-sm",
        tone.text,
        tone.bg,
        tone.border,
        look.tone === "fault" && "shadow-[0_0_16px_-4px_rgb(239_68_68/0.7)]",
        className,
      )}
      data-tone={look.tone}
    >
      <span className="relative flex h-2 w-2" aria-hidden>
        {live && <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-current opacity-50 motion-reduce:hidden" />}
        <span className="relative inline-flex h-2 w-2 rounded-full bg-current" />
      </span>
      <Icon className={size === "lg" ? "h-4 w-4" : "h-3.5 w-3.5"} aria-hidden />
      {look.label}
    </span>
  );
}
