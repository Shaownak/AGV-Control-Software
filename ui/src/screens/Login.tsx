import { ArrowRight, Eye, EyeOff, History, Lock, ShieldCheck, UserRound, Workflow } from "lucide-react";
import { motion } from "motion/react";
import { useState, type CSSProperties, type KeyboardEvent } from "react";

import { useAuth } from "../api/auth";
import { ApiError, api } from "../api/client";
import type { TokenOut } from "../api/types";
import { BRANDING } from "../branding";
import { BrandMark } from "../shell/BrandMark";
import { Button } from "../components/ui/button";
import { MOTION } from "../design-system/tokens";
import { sfx } from "../sound/engine";

/** Status colours of the travelling AGVs in the brand panel (running, charging, idle). */
const LOOP_AGVS = [
  { color: "#22c55e", at: "6%" },
  { color: "#22c55e", at: "38%" },
  { color: "#f59e0b", at: "61%" },
  { color: "#60a5fa", at: "83%" },
];

const FACTS = [
  { icon: Workflow, title: "Runs on the vehicles", text: "AGVs keep working their missions with this PC off." },
  { icon: ShieldCheck, title: "Safety on board", text: "Hardware E-stops and speed limits never depend on the network." },
  { icon: History, title: "Every action audited", text: "Commands and state changes are logged with user and time." },
];

/** A quiet plan of the hall: racks, stations and the AGV loop with AGVs travelling it (CSS only, offline). */
function FleetIllustration() {
  return (
    <div className="relative h-[260px] w-[420px]" aria-hidden>
      <svg viewBox="0 0 420 260" className="absolute inset-0 h-full w-full">
        <rect x="6" y="6" width="408" height="248" rx="14" fill="rgb(255 255 255 / 0.015)" stroke="rgb(255 255 255 / 0.08)" />
        {[0, 1, 2, 3].map((i) => (
          <rect key={`r${i}`} x={110 + (i % 2) * 120} y={i < 2 ? 92 : 148} width="80" height="20" rx="3" fill="rgb(255 255 255 / 0.05)" stroke="rgb(255 255 255 / 0.09)" />
        ))}
        <path d="M70,52 H350 Q370,52 370,72 V188 Q370,208 350,208 H70 Q50,208 50,188 V72 Q50,52 70,52 Z" fill="none" stroke="rgb(255 255 255 / 0.06)" strokeWidth="14" />
        <path d="M70,52 H350 Q370,52 370,72 V188 Q370,208 350,208 H70 Q50,208 50,188 V72 Q50,52 70,52 Z" fill="none" stroke="rgb(255 255 255 / 0.28)" strokeWidth="1.2" strokeDasharray="1 7" strokeLinecap="round" />
        {[110, 170, 230, 290].map((x) => (
          <g key={`s${x}`}>
            <line x1={x} y1="52" x2={x} y2="30" stroke="rgb(255 255 255 / 0.14)" />
            <rect x={x - 5} y="20" width="10" height="10" rx="2.5" fill="#0d0d0d" stroke="#6f93db" strokeWidth="1.2" />
          </g>
        ))}
        {[90, 130].map((y) => (
          <g key={`c${y}`}>
            <line x1="50" y1={y} x2="28" y2={y} stroke="rgb(255 255 255 / 0.14)" />
            <rect x="18" y={y - 5} width="10" height="10" rx="2.5" fill="#0d0d0d" stroke="#e2a33c" strokeWidth="1.2" />
          </g>
        ))}
      </svg>
      {LOOP_AGVS.map((a, i) => (
        <span
          key={i}
          className="fcs-loop-agv absolute left-0 top-0 block h-[11px] w-[15px] rounded-[3px] border-[1.5px] border-white/90"
          style={{ background: a.color, "--o": a.at, boxShadow: `0 0 0 4px color-mix(in srgb, ${a.color} 14%, transparent), 0 2px 6px rgb(0 0 0 / 0.6)` } as CSSProperties}
        />
      ))}
    </div>
  );
}

/** Brand side of the sign-in screen: always the dark control-room look (also in the light theme), product name,
 * the fleet illustration and what the station is (and is not) responsible for. Hidden on narrow windows. */
function BrandPanel() {
  return (
    <aside className="relative hidden w-[46%] max-w-[760px] shrink-0 flex-col justify-between overflow-hidden border-r border-white/[0.06] bg-[#101010] p-10 text-[#ededed] lg:flex">
      <div className="fcs-login-grid pointer-events-none absolute inset-x-[-25%] bottom-[-20%] h-[55%] opacity-70" aria-hidden />
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_70%_55%_at_40%_40%,rgb(255_255_255/0.05),transparent_70%)]" aria-hidden />
      <div className="relative flex items-center gap-3">
        <BrandMark className="h-8 w-8 text-[#ededed]" />
        <span className="text-[15px] font-semibold tracking-[-0.01em]">{BRANDING.productName}</span>
      </div>
      <div className="relative">
        <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6, ease: MOTION.ease }}>
          <FleetIllustration />
        </motion.div>
        <h2 className="mt-8 max-w-[24rem] text-[28px] font-semibold leading-[1.15] tracking-[-0.03em]">{BRANDING.wordmark.tagline}, in one calm view.</h2>
        <ul className="mt-7 space-y-4">
          {FACTS.map(({ icon: Icon, title, text }, i) => (
            <motion.li
              key={title}
              className="flex gap-3"
              initial={{ opacity: 0, x: -8 }}
              animate={{ opacity: 1, x: 0 }}
              transition={{ duration: 0.45, delay: 0.25 + i * 0.08, ease: MOTION.ease }}
            >
              <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-white/[0.09] bg-white/[0.04]">
                <Icon className="h-4 w-4 text-[#cfcfcf]" aria-hidden />
              </span>
              <span>
                <span className="block text-[13.5px] font-medium">{title}</span>
                <span className="block text-[13px] leading-snug text-[#8f8f8f]">{text}</span>
              </span>
            </motion.li>
          ))}
        </ul>
      </div>
      <div className="relative flex items-center justify-between text-[12px] text-[#666]">
        <span>{BRANDING.siteName}</span>
        <span>{BRANDING.vendor || BRANDING.shortName}</span>
      </div>
    </aside>
  );
}

export function Login() {
  const setSession = useAuth((s) => s.setSession);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [caps, setCaps] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: { preventDefault: () => void }) => {
    e.preventDefault();
    if (!username || !password) {
      setError("Enter your user name and password.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const out = await api<TokenOut>("/auth/login", { method: "POST", body: { username, password }, auth: false });
      sfx("login");
      setSession(out);
    } catch (err) {
      setError(err instanceof ApiError ? (err.status === 0 ? "Backend not reachable. Is it running?" : err.detail) : String(err));
    } finally {
      setBusy(false);
    }
  };
  const capsCheck = (e: KeyboardEvent<HTMLInputElement>) => setCaps(e.getModifierState("CapsLock"));

  return (
    <div className="flex h-full overflow-hidden bg-bg">
      <BrandPanel />
      <main className="relative flex min-w-0 grow items-center justify-center p-8">
        <motion.form
          onSubmit={(e) => void submit(e)}
          className="w-[360px] max-w-full"
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.5, ease: MOTION.ease }}
          noValidate
        >
          <BrandMark className="h-10 w-10 lg:hidden" />
          <h1 className="mt-6 text-[26px] font-semibold tracking-[-0.03em] lg:mt-0">Sign in</h1>
          <p className="mt-1.5 text-sm text-muted">
            to the control station · <span className="text-fg">{BRANDING.siteName}</span>
          </p>

          <div className="mt-8 space-y-4">
            <label className="block text-sm">
              <span className="mb-1.5 block text-[12.5px] font-medium text-muted">User</span>
              <span className="relative block">
                <UserRound className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-subtle" aria-hidden />
                <input className="h-11 w-full rounded-[10px] border pl-10 pr-3 text-sm" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" autoFocus />
              </span>
            </label>
            <label className="block text-sm">
              <span className="mb-1.5 flex items-center justify-between text-[12.5px] font-medium text-muted">
                Password
                {caps && <span className="text-[11.5px] font-normal text-st-warning">Caps Lock is on</span>}
              </span>
              <span className="relative block">
                <Lock className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-subtle" aria-hidden />
                <input
                  className="h-11 w-full rounded-[10px] border pl-10 pr-11 text-sm"
                  type={show ? "text" : "password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  onKeyUp={capsCheck}
                  onKeyDown={capsCheck}
                  autoComplete="current-password"
                />
                <button
                  type="button"
                  className="absolute right-1 top-1/2 flex h-9 w-9 -translate-y-1/2 items-center justify-center rounded-md text-subtle transition-colors hover:text-fg"
                  onClick={() => setShow((v) => !v)}
                  aria-label={show ? "Hide password" : "Show password"}
                >
                  {show ? <EyeOff className="h-4 w-4" aria-hidden /> : <Eye className="h-4 w-4" aria-hidden />}
                </button>
              </span>
            </label>
          </div>

          {error && (
            <motion.p className="mt-4 rounded-[10px] border border-st-fault/30 bg-st-fault/[0.08] px-3 py-2.5 text-sm text-st-fault" role="alert" initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }}>
              {error}
            </motion.p>
          )}
          <Button type="submit" variant="primary" size="lg" className="group mt-6 w-full" disabled={busy}>
            {busy ? "Signing in…" : "Sign in"}
            {!busy && <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-0.5" aria-hidden />}
          </Button>

          <div className="mt-8 flex items-start gap-2.5 border-t border-border pt-5 text-xs leading-relaxed text-subtle">
            <ShieldCheck className="mt-px h-4 w-4 shrink-0" aria-hidden />
            <span>Safety does not depend on this station: AGVs keep their own E-stops and limits. Accounts are managed by your administrator.</span>
          </div>
        </motion.form>
      </main>
    </div>
  );
}
