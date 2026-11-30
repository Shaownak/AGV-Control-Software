// Command bar (UI.2): screen title, global search / command palette (Ctrl+K), alarm bell, theme, full screen, user
// menu and the STOP ALL button, which is always visible and sits above every overlay.
import { Bell, ChevronDown, Expand, LogOut, Moon, Search, Sun, UserRound } from "lucide-react";
import { useState } from "react";

import { useAuth } from "../api/auth";
import { useTelemetry } from "../api/telemetry";
import { Kbd } from "../design-system/Field";
import { Popover } from "../design-system/Popover";
import { Switch } from "../design-system/Switch";
import { cn } from "../lib/utils";
import { toggleFullscreen } from "../native";
import { usePrefs } from "../prefs";
import { useUi } from "../store";
import { screenLabel } from "./NavRail";
import { StopAllButton } from "./StopAllButton";
import { Button } from "./ui/button";

const SEVERITY_DOT: Record<string, string> = { critical: "bg-[#ef4444]", error: "bg-[#ef4444]", warning: "bg-[#f59e0b]", info: "bg-[#3b82f6]" };

function AlarmBell() {
  const [open, setOpen] = useState(false);
  // Primitive selector for the count: the bar re-renders when it changes, not on every status message.
  const count = useTelemetry((s) => Object.keys(s.alarms).length);
  const alarms = useTelemetry((s) => s.alarms);
  const agvs = useTelemetry((s) => s.agvs);
  const setScreen = useUi((s) => s.setScreen);
  const setDrawer = useUi((s) => s.setDrawer);
  const critical = Object.values(alarms).some((a) => a.severity === "critical" || a.severity === "error");
  const list = Object.values(alarms).sort((a, b) => (b.stamp ?? 0) - (a.stamp ?? 0)).slice(0, 8);
  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className={cn(
          "relative flex h-10 items-center gap-2 rounded-lg border px-3 text-sm transition-colors",
          count ? "border-st-fault/50 bg-st-fault/10 text-st-fault" : "border-border bg-panel-2/60 text-muted hover:text-fg",
        )}
        aria-label={`Active alarms: ${count}`}
        aria-expanded={open}
        data-testid="alarm-bell"
      >
        <Bell className={cn("h-4 w-4", count && critical && "motion-safe:animate-[wiggle_1.2s_ease-in-out_infinite]")} aria-hidden />
        <span className="font-mono font-semibold tabular-nums">{count}</span>
        {count > 0 && <span className="absolute -right-1 -top-1 h-2.5 w-2.5 animate-pulse rounded-full bg-[#ef4444] shadow-[0_0_8px_#ef4444]" aria-hidden />}
      </button>
      <Popover open={open} onClose={() => setOpen(false)} label="Active alarms" className="w-96">
        <div className="flex items-center justify-between px-2 pb-2 pt-1">
          <span className="text-xs font-semibold uppercase tracking-[0.08em] text-muted">Active alarms</span>
          <span className="font-mono text-xs text-muted">{count}</span>
        </div>
        {list.length === 0 && <p className="px-2 py-4 text-center text-sm text-muted">No active alarms. All clear.</p>}
        <ul className="max-h-80 space-y-1 overflow-y-auto">
          {list.map((a) => (
            <li key={`${a.agv_id}:${a.code}`} className="flex gap-2 rounded-lg px-2 py-1.5 hover:bg-panel-2">
              <span className={cn("mt-1.5 h-2 w-2 shrink-0 rounded-full", SEVERITY_DOT[a.severity] ?? "bg-[#3b82f6]")} aria-hidden />
              <div className="min-w-0 text-sm">
                <div className="flex gap-2">
                  <span className="font-semibold">{agvs[a.agv_id]?.name ?? `AGV ${a.agv_id}`}</span>
                  <span className="font-mono text-xs text-muted">{a.code}</span>
                  <span className="ml-auto text-xs capitalize text-muted">{a.severity}</span>
                </div>
                <p className="truncate text-muted">{a.message}</p>
              </div>
            </li>
          ))}
        </ul>
        <Button
          size="sm"
          className="mt-2 w-full"
          onClick={() => {
            setOpen(false);
            setScreen("fleet");
            setDrawer(true);
          }}
        >
          Open alarms and events
        </Button>
      </Popover>
    </div>
  );
}

function UserMenu() {
  const [open, setOpen] = useState(false);
  const user = useAuth((s) => s.user);
  const logout = useAuth((s) => s.logout);
  const theme = useUi((s) => s.theme);
  const toggleTheme = useUi((s) => s.toggleTheme);
  const reduce = usePrefs((s) => s.reduceMotion);
  const setReduce = usePrefs((s) => s.setReduceMotion);
  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex h-10 items-center gap-2 rounded-lg px-2 hover:bg-panel-2"
        aria-label="User menu"
        aria-expanded={open}
      >
        <span className="flex h-8 w-8 items-center justify-center rounded-full bg-gradient-to-br from-accent to-accent-2 text-sm font-bold uppercase text-accent-fg">
          {user?.username.slice(0, 1) ?? <UserRound className="h-4 w-4" />}
        </span>
        <span className="hidden text-left leading-tight xl:block">
          <span className="block text-sm font-medium">{user?.username}</span>
          <span className="block text-xs capitalize text-muted">{user?.role}</span>
        </span>
        <ChevronDown className="h-4 w-4 text-muted" aria-hidden />
      </button>
      <Popover open={open} onClose={() => setOpen(false)} label="User menu" className="w-64">
        <div className="px-2 pb-2 pt-1">
          <div className="font-medium">{user?.username}</div>
          <div className="text-xs capitalize text-muted">{user?.role}</div>
        </div>
        <div className="space-y-0.5 border-t border-border pt-1">
          <div className="flex items-center justify-between px-2">
            <span className="text-sm">Dark theme</span>
            <Switch checked={theme === "dark"} onChange={toggleTheme} label="Dark theme" />
          </div>
          <div className="flex items-center justify-between px-2">
            <span className="text-sm">Reduce motion</span>
            <Switch checked={reduce} onChange={setReduce} label="Reduce motion" />
          </div>
        </div>
        <Button variant="ghost" className="mt-1 w-full justify-start" onClick={logout}>
          <LogOut className="h-4 w-4" aria-hidden /> Sign out
        </Button>
      </Popover>
    </div>
  );
}

export function TopBar() {
  const theme = useUi((s) => s.theme);
  const toggleTheme = useUi((s) => s.toggleTheme);
  const screen = useUi((s) => s.screen);
  const setPalette = useUi((s) => s.setPalette);

  return (
    <header className="relative z-[80] flex h-16 shrink-0 items-center gap-3 border-b border-border bg-panel/50 px-4 backdrop-blur-xl">
      <div className="min-w-0">
        <div className="truncate text-heading font-semibold tracking-tight" aria-hidden>
          {screenLabel(screen)}
        </div>
      </div>

      <button
        type="button"
        onClick={() => setPalette(true)}
        className="mx-auto flex h-10 w-full max-w-md items-center gap-2 rounded-lg border border-border-strong bg-panel-2/70 px-3 text-sm text-muted transition-colors hover:border-accent/50 hover:text-fg"
        aria-label="Search and commands (Ctrl+K)"
        data-testid="palette-open"
      >
        <Search className="h-4 w-4" aria-hidden />
        <span className="truncate">Search AGVs, screens, actions…</span>
        <span className="ml-auto flex gap-1">
          <Kbd>Ctrl</Kbd>
          <Kbd>K</Kbd>
        </span>
      </button>

      <div className="flex items-center gap-1.5">
        <AlarmBell />
        <Button variant="ghost" size="icon" onClick={toggleTheme} aria-label="Toggle light/dark theme">
          {theme === "dark" ? <Sun className="h-5 w-5" /> : <Moon className="h-5 w-5" />}
        </Button>
        <Button variant="ghost" size="icon" onClick={() => void toggleFullscreen()} aria-label="Toggle full screen (kiosk)">
          <Expand className="h-5 w-5" />
        </Button>
        <UserMenu />
        <div className="ml-1">
          <StopAllButton />
        </div>
      </div>
    </header>
  );
}
