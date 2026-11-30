import { MotionConfig, motion } from "motion/react";
import { lazy, Suspense, useEffect } from "react";

import { useAuth } from "./api/auth";
import { NavRail, screenLabel } from "./components/NavRail";
import { Toasts } from "./components/Toasts";
import { TopBar } from "./components/TopBar";
import { SkeletonCard } from "./design-system/Skeleton";
import { useFleetSamplers } from "./fleet/kpis";
import { MOTION } from "./design-system/tokens";
import { useLiveTelemetry, useShortcuts } from "./Live";
import { usePrefs } from "./prefs";
import { FleetOverview } from "./screens/FleetOverview";
import { Login } from "./screens/Login";
import { CommandPalette } from "./shell/CommandPalette";
import { ErrorBoundary } from "./shell/ErrorBoundary";
import { SafetyBanners } from "./shell/SafetyBanners";
import { Splash } from "./shell/Splash";
import { TitleBar } from "./shell/TitleBar";
import { useAppearance } from "./shell/useAppearance";
import { useSoundEvents } from "./sound/useSoundEvents";
import { useUi, type Screen } from "./store";
import { detectQuality } from "./three/quality";

// Code-split screens: 3D, charts and the editors load when first opened, so cold start stays fast.
const ManualDrive = lazy(() => import("./screens/ManualDrive").then((m) => ({ default: m.ManualDrive })));
const MapStudio = lazy(() => import("./screens/MapStudio").then((m) => ({ default: m.MapStudio })));
const Missions = lazy(() => import("./screens/Missions").then((m) => ({ default: m.Missions })));
const Tuning = lazy(() => import("./screens/Tuning").then((m) => ({ default: m.Tuning })));
const Diagnostics = lazy(() => import("./screens/Diagnostics").then((m) => ({ default: m.Diagnostics })));
const Replay = lazy(() => import("./screens/Replay").then((m) => ({ default: m.Replay })));
const Settings = lazy(() => import("./screens/Settings").then((m) => ({ default: m.Settings })));
const AgvDetail = lazy(() => import("./screens/AgvDetail").then((m) => ({ default: m.AgvDetail })));
const Showcase = lazy(() => import("./screens/Showcase").then((m) => ({ default: m.Showcase })));

function ScreenFallback() {
  return (
    <div className="grid h-full grid-cols-3 gap-4 p-4" role="status" aria-live="polite">
      <span className="sr-only">Loading screen…</span>
      <SkeletonCard lines={6} />
      <SkeletonCard lines={8} className="col-span-2" />
    </div>
  );
}

function ScreenView({ screen }: { screen: Screen }) {
  switch (screen) {
    case "fleet":
      return <FleetOverview />;
    case "agv":
      return <AgvDetail />;
    case "drive":
      return <ManualDrive />;
    case "map":
      return <MapStudio />;
    case "missions":
      return <Missions />;
    case "tuning":
      return <Tuning />;
    case "diagnostics":
      return <Diagnostics />;
    case "replay":
      return <Replay />;
    case "settings":
      return <Settings />;
    case "showcase":
      return import.meta.env.DEV ? <Showcase /> : <FleetOverview />;
  }
}

function Shell() {
  useLiveTelemetry();
  useShortcuts();
  useSoundEvents();
  useFleetSamplers();
  useEffect(() => {
    detectQuality(); // first run: pick the Auto 3D preset from the GPU
  }, []);
  const screen = useUi((s) => s.screen);
  return (
    <div className="flex h-full flex-col">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-[90] focus:rounded-md focus:bg-panel-3 focus:p-2">
        Skip to content
      </a>
      <TitleBar />
      <TopBar />
      <SafetyBanners />
      <div className="flex min-h-0 grow">
        <NavRail />
        <main id="main" className="relative min-w-0 grow" tabIndex={-1}>
          <h1 className="sr-only">{screenLabel(screen)}</h1>
          {/* Route transition: fade + slight depth on enter only, so switching screens never waits. */}
          <motion.div
            key={screen}
            className="h-full"
            initial={{ opacity: 0, y: 8, scale: 0.995 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            transition={{ duration: MOTION.slow, ease: MOTION.ease }}
          >
            <ErrorBoundary resetKey={screen} onHome={() => useUi.getState().setScreen("fleet")}>
              <Suspense fallback={<ScreenFallback />}>
                <ScreenView screen={screen} />
              </Suspense>
            </ErrorBoundary>
          </motion.div>
          <Toasts inline />
        </main>
      </div>
      <CommandPalette />
    </div>
  );
}

export function App() {
  const token = useAuth((s) => s.token);
  const reduce = usePrefs((s) => s.reduceMotion);
  const splashSeen = usePrefs((s) => s.splashSeen);
  useAppearance();
  useEffect(() => {
    document.title = token ? `${screenLabel(useUi.getState().screen)} · Fleet Control Station` : "Fleet Control Station";
  }, [token]);
  return (
    <MotionConfig reducedMotion={reduce ? "always" : "user"}>
      {token ? <Shell /> : <Login />}
      {!splashSeen && <Splash />}
      {!token && <Toasts />}
    </MotionConfig>
  );
}
