import { ArrowRight, Eye, EyeOff, Lock, UserRound } from "lucide-react";
import { motion } from "motion/react";
import { useState } from "react";

import { useAuth } from "../api/auth";
import { ApiError, api } from "../api/client";
import type { TokenOut } from "../api/types";
import { BRANDING } from "../branding";
import { Button } from "../components/ui/button";
import { MOTION } from "../design-system/tokens";
import { sfx } from "../sound/engine";

/** Slowly moving ambient backdrop (CSS only: light, offline, no WebGL needed before sign-in). */
export function AmbientBackdrop() {
  return (
    <div className="pointer-events-none absolute inset-0 overflow-hidden" aria-hidden>
      <div className="fcs-ambient-blob left-[-10%] top-[-20%] h-[60vh] w-[60vh] bg-[radial-gradient(circle,var(--fcs-accent-glow),transparent_65%)]" />
      <div className="fcs-ambient-blob fcs-ambient-blob-2 bottom-[-25%] right-[-10%] h-[70vh] w-[70vh] bg-[radial-gradient(circle,rgb(124_140_255/0.22),transparent_65%)]" />
      <div className="fcs-login-grid absolute inset-x-[-25%] bottom-[-15%] h-[55%]" />
    </div>
  );
}

export function Login() {
  const setSession = useAuth((s) => s.setSession);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: { preventDefault: () => void }) => {
    e.preventDefault();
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

  return (
    <div className="relative flex h-full items-center justify-center overflow-hidden">
      <AmbientBackdrop />
      <motion.form
        onSubmit={(e) => void submit(e)}
        className="glass-2 relative w-[400px] max-w-[92vw] space-y-5 rounded-2xl p-8"
        initial={{ opacity: 0, y: 16, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ duration: 0.5, ease: MOTION.ease }}
      >
        <div className="flex flex-col items-center gap-3 pb-2 text-center">
          <img src={BRANDING.logoUrl} alt="" className="h-14 w-14 drop-shadow-[0_0_18px_var(--fcs-accent-glow)]" />
          <div>
            <h1 className="text-title font-semibold">{BRANDING.productName}</h1>
            <p className="mt-1 text-sm text-muted">Sign in to the control station · {BRANDING.siteName}</p>
          </div>
        </div>
        <label className="block space-y-1.5 text-sm">
          <span className="text-xs font-medium text-muted">User</span>
          <span className="relative block">
            <UserRound className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-subtle" aria-hidden />
            <input className="h-12 w-full rounded-lg border pl-10 pr-3 text-body" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" autoFocus />
          </span>
        </label>
        <label className="block space-y-1.5 text-sm">
          <span className="text-xs font-medium text-muted">Password</span>
          <span className="relative block">
            <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-subtle" aria-hidden />
            <input
              className="h-12 w-full rounded-lg border pl-10 pr-11 text-body"
              type={show ? "text" : "password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
            />
            <button
              type="button"
              className="absolute right-1 top-1/2 flex h-10 w-10 -translate-y-1/2 items-center justify-center rounded-md text-muted hover:text-fg"
              onClick={() => setShow((v) => !v)}
              aria-label={show ? "Hide password" : "Show password"}
            >
              {show ? <EyeOff className="h-4 w-4" aria-hidden /> : <Eye className="h-4 w-4" aria-hidden />}
            </button>
          </span>
        </label>
        {error && (
          <motion.p className="rounded-lg border border-st-fault/40 bg-st-fault/10 px-3 py-2 text-sm text-st-fault" role="alert" initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }}>
            {error}
          </motion.p>
        )}
        <Button type="submit" variant="primary" size="lg" className="group w-full" disabled={busy || !username || !password}>
          {busy ? "Signing in…" : "Sign in"}
          {!busy && <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-0.5" aria-hidden />}
        </Button>
        <p className="text-center text-xs text-subtle">Safety does not depend on this station: AGVs keep their own E-stops and limits.</p>
      </motion.form>
    </div>
  );
}
