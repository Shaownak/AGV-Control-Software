import { cn } from "../lib/utils";
import { TONE_CLASS, type StatusLook } from "../status";

export function StatusBadge({ look, className }: { look: StatusLook; className?: string }) {
  const Icon = look.icon;
  const tone = TONE_CLASS[look.tone];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs font-semibold",
        tone.text,
        tone.bg,
        tone.border,
        className,
      )}
      data-tone={look.tone}
    >
      <Icon className="h-3.5 w-3.5" aria-hidden />
      {look.label}
    </span>
  );
}
