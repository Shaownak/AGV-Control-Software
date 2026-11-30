import { Activity, Bot, ChevronsLeft, ChevronsRight, Gamepad2, History, LayoutGrid, ListChecks, Map, Palette, Settings, SlidersHorizontal } from "lucide-react";
import { motion } from "motion/react";

import { MOTION } from "../design-system/tokens";
import { cn } from "../lib/utils";
import { usePrefs } from "../prefs";
import { useUi, type Screen } from "../store";

export const ITEMS: { screen: Screen; label: string; icon: typeof Map; hint: string; short?: string }[] = [
  { screen: "fleet", label: "Fleet", icon: LayoutGrid, hint: "Fleet overview, live map and alarms" },
  { screen: "agv", label: "AGV Detail", short: "AGV", icon: Bot, hint: "Selected AGV: 3D, cameras, telemetry" },
  { screen: "drive", label: "Manual", icon: Gamepad2, hint: "Manual drive cockpit" },
  { screen: "map", label: "Map Studio", icon: Map, hint: "Maps, SLAM, route graph editor" },
  { screen: "missions", label: "Missions", icon: ListChecks, hint: "Build, publish and run missions" },
  { screen: "tuning", label: "Tuning", icon: SlidersHorizontal, hint: "Parameters and calibration wizards" },
  { screen: "diagnostics", label: "Diagnostics", icon: Activity, hint: "Health, faults, self-test, logs" },
  { screen: "replay", label: "Replay", icon: History, hint: "Replay recorded fleet history" },
  { screen: "settings", label: "Settings", icon: Settings, hint: "Appearance, sound, users, site" },
];

/** Design-system showcase: development builds only. */
export const DEV_ITEMS: typeof ITEMS = import.meta.env.DEV
  ? [{ screen: "showcase", label: "Showcase", icon: Palette, hint: "Design system (dev only)" }]
  : [];

export function screenLabel(screen: Screen): string {
  return [...ITEMS, ...DEV_ITEMS].find((i) => i.screen === screen)?.label ?? "Fleet Control Station";
}

/** Slim icon rail, expandable to labels. The active item has an animated glowing indicator (shared layout). */
export function NavRail() {
  const screen = useUi((s) => s.screen);
  const setScreen = useUi((s) => s.setScreen);
  const expanded = usePrefs((s) => s.railExpanded);
  const toggle = usePrefs((s) => s.toggleRail);
  return (
    <nav
      className={cn(
        "relative flex shrink-0 flex-col gap-1 border-r border-border bg-panel/60 py-3 backdrop-blur-xl transition-[width] duration-200 ease-out",
        expanded ? "w-52" : "w-[76px]",
      )}
      aria-label="Screens"
    >
      {[...ITEMS, ...DEV_ITEMS].map(({ screen: s, label, short, icon: Icon, hint }) => {
        const active = screen === s;
        return (
          <button
            key={s}
            type="button"
            onClick={() => setScreen(s)}
            aria-current={active ? "page" : undefined}
            title={expanded ? hint : `${label}: ${hint}`}
            data-sfx="tick"
            data-testid={`nav-${s}`}
            className={cn(
              "group relative mx-2.5 flex items-center rounded-lg transition-colors",
              expanded ? "h-11 gap-3 px-3" : "h-14 flex-col justify-center gap-1 px-1",
              active ? "text-fg" : "text-muted hover:bg-panel-2/70 hover:text-fg",
            )}
          >
            {active && (
              <motion.span
                layoutId="rail-active"
                transition={MOTION.spring}
                className="absolute inset-0 rounded-lg border border-accent/40 bg-accent/10 shadow-[0_0_24px_-8px_var(--fcs-accent-glow)]"
              />
            )}
            {active && (
              <motion.span
                layoutId="rail-bar"
                transition={MOTION.spring}
                className="absolute -left-2.5 top-1/2 h-6 w-1 -translate-y-1/2 rounded-r-full bg-accent shadow-[0_0_12px_var(--fcs-accent)]"
              />
            )}
            <Icon className={cn("relative h-5 w-5 transition-transform group-hover:scale-110", active && "text-accent-strong")} aria-hidden />
            <span className={cn("relative font-medium", expanded ? "text-sm" : "text-[12px] leading-none")}>{expanded ? label : (short ?? label)}</span>
          </button>
        );
      })}
      <button
        type="button"
        onClick={toggle}
        className="mx-2.5 mt-auto flex h-10 items-center justify-center gap-2 rounded-lg text-muted hover:bg-panel-2/70 hover:text-fg"
        aria-label={expanded ? "Collapse navigation" : "Expand navigation"}
        aria-expanded={expanded}
      >
        {expanded ? <ChevronsLeft className="h-4 w-4" aria-hidden /> : <ChevronsRight className="h-4 w-4" aria-hidden />}
        {expanded && <span className="text-xs">Collapse</span>}
      </button>
    </nav>
  );
}
