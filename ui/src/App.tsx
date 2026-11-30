import { useEffect } from "react";

import { useAuth } from "./api/auth";
import { NavRail } from "./components/NavRail";
import { Toasts } from "./components/Toasts";
import { TopBar } from "./components/TopBar";
import { useLiveTelemetry, useShortcuts } from "./Live";
import { FleetOverview } from "./screens/FleetOverview";
import { Login } from "./screens/Login";
import { ManualDrive } from "./screens/ManualDrive";
import { Diagnostics } from "./screens/Diagnostics";
import { MapStudio } from "./screens/MapStudio";
import { Placeholder } from "./screens/Placeholder";
import { Replay } from "./screens/Replay";
import { Settings } from "./screens/Settings";
import { Tuning } from "./screens/Tuning";
import { useUi } from "./store";

function Shell() {
  useLiveTelemetry();
  useShortcuts();
  const screen = useUi((s) => s.screen);
  return (
    <div className="flex h-full flex-col">
      <TopBar />
      <div className="flex min-h-0 grow">
        <NavRail />
        <main className="min-w-0 grow">
          {screen === "fleet" && <FleetOverview />}
          {screen === "drive" && <ManualDrive />}
          {screen === "map" && <MapStudio />}
          {screen === "diagnostics" && <Diagnostics />}
          {screen === "settings" && <Settings />}
          {screen === "tuning" && <Tuning />}
          {screen === "replay" && <Replay />}
          {!["fleet", "drive", "map", "diagnostics", "settings", "tuning", "replay"].includes(screen) && (
            <Placeholder screen={screen} />
          )}
        </main>
      </div>
    </div>
  );
}

export function App() {
  const token = useAuth((s) => s.token);
  const theme = useUi((s) => s.theme);
  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
  }, [theme]);
  return (
    <>
      {token ? <Shell /> : <Login />}
      <Toasts />
    </>
  );
}
