import { Bell, Expand, LogOut, Moon, Sun, Truck, Wifi, WifiOff } from "lucide-react";

import { useAuth } from "../api/auth";
import { useTelemetry } from "../api/telemetry";
import { cn } from "../lib/utils";
import { toggleFullscreen } from "../native";
import { useUi } from "../store";
import { StopAllButton } from "./StopAllButton";
import { Button } from "./ui/button";

export function TopBar() {
  const user = useAuth((s) => s.user);
  const logout = useAuth((s) => s.logout);
  const { theme, toggleTheme, setScreen } = useUi();
  // Primitive selectors: the bar re-renders when a count changes, not on every status message.
  const total = useTelemetry((s) => Object.keys(s.agvs).length);
  const online = useTelemetry((s) => Object.values(s.agvs).filter((a) => a.online).length);
  const alarmCount = useTelemetry((s) => Object.keys(s.alarms).length);
  const connection = useTelemetry((s) => s.connection);
  const linkOk = connection === "open";

  return (
    <header className="flex h-16 shrink-0 items-center gap-4 border-b border-border bg-panel px-4">
      <div className="flex items-center gap-2">
        <Truck className="h-6 w-6 text-st-idle" aria-hidden />
        <div className="leading-tight">
          <div className="font-semibold">Fleet Control Station</div>
          <div className="text-xs text-muted">Site: main hall</div>
        </div>
      </div>

      <div className="ml-4 flex items-center gap-2 text-sm" title="AGVs online">
        <span className="font-semibold">{online}</span>
        <span className="text-muted">/ {total} online</span>
      </div>

      <button
        type="button"
        onClick={() => setScreen("fleet")}
        className={cn("flex items-center gap-1.5 rounded-md px-2 py-1 text-sm", alarmCount ? "bg-st-fault/15 text-st-fault" : "text-muted")}
        title="Active alarms"
      >
        <Bell className="h-4 w-4" aria-hidden />
        {alarmCount} alarm{alarmCount === 1 ? "" : "s"}
      </button>

      <span className={cn("flex items-center gap-1 text-xs", linkOk ? "text-st-running" : "text-st-fault")} title="Backend connection">
        {linkOk ? <Wifi className="h-4 w-4" aria-hidden /> : <WifiOff className="h-4 w-4" aria-hidden />}
        {linkOk ? "Live" : connection === "connecting" ? "Connecting…" : "Backend offline"}
      </span>

      <div className="ml-auto flex items-center gap-2">
        <Button variant="ghost" size="icon" onClick={toggleTheme} aria-label="Toggle light/dark theme">
          {theme === "dark" ? <Sun className="h-5 w-5" /> : <Moon className="h-5 w-5" />}
        </Button>
        <Button variant="ghost" size="icon" onClick={() => void toggleFullscreen()} aria-label="Toggle full screen (kiosk)">
          <Expand className="h-5 w-5" />
        </Button>
        <div className="text-right text-sm leading-tight">
          <div className="font-medium">{user?.username}</div>
          <div className="text-xs capitalize text-muted">{user?.role}</div>
        </div>
        <Button variant="ghost" size="icon" onClick={logout} aria-label="Log out">
          <LogOut className="h-5 w-5" />
        </Button>
        <StopAllButton />
      </div>
    </header>
  );
}
