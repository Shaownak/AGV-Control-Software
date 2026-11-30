import { Activity, Gamepad2, History, LayoutGrid, ListChecks, Map, Settings, SlidersHorizontal } from "lucide-react";

import { cn } from "../lib/utils";
import { useUi, type Screen } from "../store";

export const ITEMS: { screen: Screen; label: string; icon: typeof Map }[] = [
  { screen: "fleet", label: "Fleet", icon: LayoutGrid },
  { screen: "drive", label: "Manual", icon: Gamepad2 },
  { screen: "map", label: "Map Studio", icon: Map },
  { screen: "missions", label: "Missions", icon: ListChecks },
  { screen: "tuning", label: "Tuning", icon: SlidersHorizontal },
  { screen: "diagnostics", label: "Diagnostics", icon: Activity },
  { screen: "replay", label: "Replay", icon: History },
  { screen: "settings", label: "Settings", icon: Settings },
];

export function NavRail() {
  const { screen, setScreen } = useUi();
  return (
    <nav className="flex w-20 shrink-0 flex-col gap-1 border-r border-border bg-panel py-2" aria-label="Screens">
      {ITEMS.map(({ screen: s, label, icon: Icon }) => (
        <button
          key={s}
          type="button"
          onClick={() => setScreen(s)}
          aria-current={screen === s ? "page" : undefined}
          className={cn(
            "mx-2 flex flex-col items-center gap-1 rounded-md py-2 text-[11px] font-medium",
            screen === s ? "bg-st-idle/15 text-st-idle" : "text-muted hover:bg-panel-2 hover:text-fg",
          )}
        >
          <Icon className="h-5 w-5" aria-hidden />
          {label}
        </button>
      ))}
    </nav>
  );
}
