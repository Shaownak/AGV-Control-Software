import { MotionConfig } from "motion/react";

import { useAuth } from "./api/auth";
import { ITEMS, NavRail } from "./components/NavRail";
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
import { ConnectionBanner } from "./components/ConnectionBanner";
import { Missions } from "./screens/Missions";
import { Settings } from "./screens/Settings";
import { Tuning } from "./screens/Tuning";
import { useUi } from "./store";
import { usePrefs } from "./prefs";
import { useAppearance } from "./shell/useAppearance";

function Shell() {
  useLiveTelemetry();
  useShortcuts();
  const screen = useUi((s) => s.screen);
  return (
    <div className="flex h-full flex-col">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-panel focus:p-2">
        Skip to content
      </a>
      <TopBar />
      <ConnectionBanner />
      <div className="flex min-h-0 grow">
        <NavRail />
        <main id="main" className="min-w-0 grow" tabIndex={-1}>
          <h1 className="sr-only">{ITEMS.find((i) => i.screen === screen)?.label ?? "Fleet Control Station"}</h1>
          {screen === "fleet" && <FleetOverview />}
          {screen === "drive" && <ManualDrive />}
          {screen === "map" && <MapStudio />}
          {screen === "diagnostics" && <Diagnostics />}
          {screen === "settings" && <Settings />}
          {screen === "tuning" && <Tuning />}
          {screen === "replay" && <Replay />}
          {screen === "missions" && <Missions />}
          {!["fleet", "drive", "map", "missions", "diagnostics", "settings", "tuning", "replay"].includes(screen) && (
            <Placeholder screen={screen} />
          )}
        </main>
      </div>
    </div>
  );
}

export function App() {
  const token = useAuth((s) => s.token);
  const reduce = usePrefs((s) => s.reduceMotion);
  useAppearance();
  return (
    <MotionConfig reducedMotion={reduce ? "always" : "user"}>
      {token ? <Shell /> : <Login />}
      <Toasts />
    </MotionConfig>
  );
}
