// Re-export of the design system status chip (src/design-system/StatusChip.tsx).
import { StatusChip } from "../design-system/StatusChip";
import type { StatusLook } from "../status";

export function StatusBadge({ look, className }: { look: StatusLook; className?: string }) {
  return <StatusChip look={look} className={className} />;
}
