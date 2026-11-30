// Cinematic boot splash (UI.4). Plays once per app start (cold start), shows REAL startup progress (bootSteps.ts),
// can be skipped with a click or any key, and never waits longer than the work (plus a short minimum so the reveal
// reads). A critical alarm ends it at once so it can never hide one.
import { AlertTriangle, Check, Loader2 } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef, useState } from "react";

import { useAuth } from "../api/auth";
import { useTelemetry } from "../api/telemetry";
import { BRANDING } from "../branding";
import { MOTION } from "../design-system/tokens";
import { cn } from "../lib/utils";
import { motionReduced, usePrefs } from "../prefs";
import { sfx, sound } from "../sound/engine";
import { initialSteps, runBoot, type BootStep } from "./bootSteps";
import { SplashAgv } from "./SplashAgv";

/** Minimum time for the reveal (ms). With reduced motion the splash only waits for the work. */
export const SPLASH_MIN_MS = 2400;
const EXIT_MS = 450;

export function splashDisabled(): boolean {
  return typeof window !== "undefined" && new URLSearchParams(window.location.search).get("splash") === "0";
}

export function Splash() {
  const markSeen = usePrefs((s) => s.markSplashSeen);
  const [steps, setSteps] = useState<BootStep[]>(() => initialSteps(!!useAuth.getState().token));
  const [leaving, setLeaving] = useState(false);
  const done = useRef(false);
  const critical = useTelemetry((s) => Object.values(s.alarms).some((a) => a.severity === "critical"));

  const finish = () => {
    if (done.current) return;
    done.current = true;
    setLeaving(true);
    setTimeout(markSeen, EXIT_MS);
  };

  useEffect(() => {
    if (splashDisabled()) {
      markSeen();
      return;
    }
    const ctl = new AbortController();
    const t0 = performance.now();
    sound.unlock();
    sfx("startup");
    void runBoot(
      (id, patch) => setSteps((prev) => prev.map((s) => (s.id === id ? { ...s, ...patch } : s))),
      ctl.signal,
    ).then(() => {
      const wait = motionReduced() ? 250 : Math.max(250, SPLASH_MIN_MS - (performance.now() - t0));
      setTimeout(finish, wait);
    });
    const skip = () => finish();
    window.addEventListener("keydown", skip);
    return () => {
      ctl.abort();
      window.removeEventListener("keydown", skip);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (critical) finish();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [critical]);

  const allDone = steps.every((s) => s.state === "done" || s.state === "warn");
  return (
    <AnimatePresence>
      {!leaving && (
        <motion.div
          className="fixed inset-0 z-[75] flex cursor-pointer select-none flex-col items-center justify-center overflow-hidden bg-[#05070b] text-[#e8edf5]"
          initial={{ opacity: 1 }}
          exit={{ opacity: 0, scale: 1.03, transition: { duration: EXIT_MS / 1000, ease: MOTION.ease } }}
          onClick={finish}
          role="status"
          aria-live="polite"
          aria-label="Starting Fleet Control Station"
          data-testid="splash"
        >
          {/* Perspective grid floor + soft horizon glow + drifting particles. */}
          <div className="fcs-splash-floor pointer-events-none absolute inset-x-[-20%] bottom-[-10%] h-[60%]" aria-hidden />
          <div className="pointer-events-none absolute inset-x-0 top-[38%] h-64 bg-[radial-gradient(ellipse_at_center,rgb(34_211_238/0.18),transparent_65%)]" aria-hidden />
          <div className="fcs-particles pointer-events-none absolute inset-0" aria-hidden>
            {Array.from({ length: 24 }, (_, i) => (
              <span key={i} style={{ left: `${(i * 37) % 100}%`, top: `${(i * 53) % 90}%`, animationDelay: `${(i % 8) * 0.4}s` }} />
            ))}
          </div>

          <div className="relative flex flex-col items-center">
            <SplashAgv lit={allDone || steps[2]?.state === "done"} />
            <div className="fcs-sweep -mt-2 flex items-center gap-4 px-6 py-2">
              <img src={BRANDING.logoUrl} alt="" className="fcs-splash-logo h-14 w-14" />
              <div>
                <div className="fcs-splash-word text-[2.6rem] font-semibold leading-none tracking-[-0.035em]">{BRANDING.wordmark.title}</div>
                <div className="mt-1.5 text-sm uppercase tracking-[0.32em] text-[#8fa1b8]">{BRANDING.wordmark.tagline}</div>
              </div>
            </div>

            <ol className="mt-10 w-80 space-y-2.5" aria-label="Startup progress">
              {steps.map((s, i) => (
                <motion.li
                  key={s.id}
                  className="flex items-center gap-3 text-sm"
                  initial={{ opacity: 0, x: -8 }}
                  animate={{ opacity: s.state === "pending" ? 0.4 : 1, x: 0 }}
                  transition={{ delay: 0.5 + i * 0.08, duration: MOTION.base }}
                >
                  <span
                    className={cn(
                      "flex h-5 w-5 shrink-0 items-center justify-center rounded-full border",
                      s.state === "done" && "border-[#22d3ee] bg-[#22d3ee]/15 text-[#22d3ee] shadow-[0_0_12px_-2px_#22d3ee]",
                      s.state === "warn" && "border-[#f59e0b] text-[#f59e0b]",
                      s.state === "active" && "border-[#22d3ee]/60 text-[#22d3ee]",
                      s.state === "pending" && "border-white/20",
                    )}
                  >
                    {s.state === "done" && <Check className="h-3 w-3" aria-hidden />}
                    {s.state === "warn" && <AlertTriangle className="h-3 w-3" aria-hidden />}
                    {s.state === "active" && <Loader2 className="h-3 w-3 animate-spin" aria-hidden />}
                  </span>
                  <span className={cn(s.state === "done" ? "text-[#e8edf5]" : "text-[#b4c0d0]")}>{s.label}</span>
                  {s.detail && <span className="ml-auto text-xs text-[#8fa1b8]">{s.detail}</span>}
                  <span className="sr-only">{s.state === "done" ? "done" : s.state === "warn" ? "warning" : s.state === "active" ? "in progress" : "waiting"}</span>
                </motion.li>
              ))}
            </ol>
          </div>
          <div className="absolute bottom-6 text-xs tracking-wide text-[#8fa1b8]">Click or press any key to skip</div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
