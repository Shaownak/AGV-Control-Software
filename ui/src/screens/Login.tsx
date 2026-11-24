import { Truck } from "lucide-react";
import { useState } from "react";

import { useAuth } from "../api/auth";
import { ApiError, api } from "../api/client";
import type { TokenOut } from "../api/types";
import { Button } from "../components/ui/button";

export function Login() {
  const setSession = useAuth((s) => s.setSession);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: { preventDefault: () => void }) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setSession(await api<TokenOut>("/auth/login", { method: "POST", body: { username, password }, auth: false }));
    } catch (err) {
      setError(err instanceof ApiError ? (err.status === 0 ? "Backend not reachable. Is it running?" : err.detail) : String(err));
    } finally {
      setBusy(false);
    }
  };

  const field = "h-11 w-full rounded-md border border-border bg-panel-2 px-3 text-fg outline-none focus:border-st-idle";
  return (
    <div className="flex h-full items-center justify-center">
      <form onSubmit={(e) => void submit(e)} className="w-80 space-y-4 rounded-lg border border-border bg-panel p-6">
        <div className="flex items-center gap-2">
          <Truck className="h-7 w-7 text-st-idle" aria-hidden />
          <h1 className="text-lg font-semibold">Fleet Control Station</h1>
        </div>
        <label className="block space-y-1 text-sm">
          <span className="text-muted">User</span>
          <input className={field} value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" autoFocus />
        </label>
        <label className="block space-y-1 text-sm">
          <span className="text-muted">Password</span>
          <input className={field} type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
        </label>
        {error && (
          <p className="text-sm text-st-fault" role="alert">
            {error}
          </p>
        )}
        <Button type="submit" variant="primary" className="w-full" disabled={busy || !username || !password}>
          {busy ? "Signing in…" : "Sign in"}
        </Button>
      </form>
    </div>
  );
}
