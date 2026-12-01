import { Activity, Bot, Gamepad2, History, LayoutGrid, ListChecks, Map, Palette, PanelLeftClose, PanelLeftOpen, Settings, SlidersHorizontal } from "lucide-react";
import { motion } from "motion/react";
import { useState } from "react";

import { MOTION } from "../design-system/tokens";
import { cn } from "../lib/utils";
import { useWide } from "../lib/useViewport";
import { usePrefs } from "../prefs";
import { useUi, type Screen } from "../store";

export interface NavItem {
  screen: Screen;
  label: string;
  icon: typeof Map;
  hint: string;
  group: "Operate" | "Plan" | "Maintain" | "System";
}

export const ITEMS: NavItem[] = [
  { screen: "fleet", label: "Fleet", icon: LayoutGrid, hint: "Fleet overview, live map and alarms", group: "Operate" },
  { screen: "agv", label: "AGV Detail", icon: Bot, hint: "Selected AGV: 3D, cameras, telemetry", group: "Operate" },
  { screen: "drive", label: "Manual Drive", icon: Gamepad2, hint: "Manual drive cockpit", group: "Operate" },
  { screen: "map", label: "Map Studio", icon: Map, hint: "Maps, SLAM, route graph editor", group: "Plan" },
  { screen: "missions", label: "Missions", icon: ListChecks, hint: "Build, publish and run missions", group: "Plan" },
  { screen: "tuning", label: "Tuning", icon: SlidersHorizontal, hint: "Parameters and calibration wizards", group: "Maintain" },
  { screen: "diagnostics", label: "Diagnostics", icon: Activity, hint: "Health, faults, self-test, logs", group: "Maintain" },
  { screen: "replay", label: "Replay", icon: History, hint: "Replay recorded fleet history", group: "Maintain" },
  { screen: "settings", label: "Settings", icon: Settings, hint: "Appearance, sound, users, site", group: "System" },
];

/** Design-system showcase: development builds only. */
export const DEV_ITEMS: NavItem[] = import.meta.env.DEV
  ? [{ screen: "showcase", label: "Showcase", icon: Palette, hint: "Design system (dev only)", group: "System" }]
  : [];

export function screenLabel(screen: Screen): string {
  return [...ITEMS, ...DEV_ITEMS].find((i) => i.screen === screen)?.label ?? "Fleet Control Station";
}

const GROUPS: NavItem["group"][] = ["Operate", "Plan", "Maintain", "System"];

/** Sidebar: grouped sections with icon + label rows when expanded, an icon-only rail (with tooltips) when collapsed.
 * The active row is a quiet filled pill with an animated position (shared layout); no borders, no glow. */
export function NavRail() {
  const screen = useUi((s) => s.screen);
  const setScreen = useUi((s) => s.setScreen);
  const pref = usePrefs((s) => s.railExpanded);
  const togglePref = usePrefs((s) => s.toggleRail);
  // On a laptop-size window the rail starts as icons (more room for the content); opening it there lasts for the session.
  const wide = useWide();
  const [narrowOpen, setNarrowOpen] = useState(false);
  const expanded = wide ? pref : narrowOpen;
  const toggle = () => (wide ? togglePref() : setNarrowOpen((o) => !o));
  const all = [...ITEMS, ...DEV_ITEMS];
  return (
    <nav
      className={cn("relative flex shrink-0 flex-col border-r border-border bg-bg transition-[width] duration-200 ease-out", expanded ? "w-56" : "w-[60px]")}
      aria-label="Screens"
    >
      <div className="flex min-h-0 grow flex-col gap-4 overflow-y-auto px-2.5 py-4">
        {GROUPS.map((g) => {
          const items = all.filter((i) => i.group === g);
          if (!items.length) return null;
          return (
            <div key={g} className="flex flex-col gap-0.5">
              {expanded ? (
                <div className="px-2.5 pb-1 text-[11.5px] font-medium tracking-[0.01em] text-subtle">{g}</div>
              ) : (
                <div className="mx-auto mb-1 h-px w-5 bg-border first:hidden" aria-hidden />
              )}
              {items.map(({ screen: s, label, icon: Icon, hint }) => {
                const active = screen === s;
                return (
                  <button
                    key={s}
                    type="button"
                    onClick={() => setScreen(s)}
                    aria-current={active ? "page" : undefined}
                    aria-label={expanded ? undefined : label}
                    title={expanded ? hint : `${label}: ${hint}`}
                    data-sfx="tick"
                    data-testid={`nav-${s}`}
                    className={cn(
                      "group relative flex h-9 items-center rounded-md text-[13.5px] font-medium transition-colors",
                      expanded ? "gap-2.5 px-2.5" : "justify-center",
                      active ? "text-fg" : "text-muted hover:bg-fg/[0.05] hover:text-fg",
                    )}
                  >
                    {active && <motion.span layoutId="rail-active" transition={MOTION.spring} className="absolute inset-0 rounded-md bg-fg/[0.08]" />}
                    <Icon className="relative h-[18px] w-[18px] shrink-0" strokeWidth={active ? 2 : 1.7} aria-hidden />
                    {expanded && <span className="relative truncate">{label}</span>}
                  </button>
                );
              })}
            </div>
          );
        })}
      </div>
      <div className="border-t border-border p-2.5">
        <button
          type="button"
          onClick={toggle}
          className={cn("flex h-9 w-full items-center rounded-md text-[13px] text-muted transition-colors hover:bg-fg/[0.05] hover:text-fg", expanded ? "gap-2.5 px-2.5" : "justify-center")}
          aria-label={expanded ? "Collapse navigation" : "Expand navigation"}
          aria-expanded={expanded}
        >
          {expanded ? <PanelLeftClose className="h-[18px] w-[18px]" aria-hidden /> : <PanelLeftOpen className="h-[18px] w-[18px]" aria-hidden />}
          {expanded && <span>Collapse</span>}
        </button>
      </div>
    </nav>
  );
}
