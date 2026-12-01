// Settings sections added by the UI Transformation (UI.13): General, Appearance & Branding, Sound, Quality, Network.
// They change only per-device preferences (src/prefs.ts, useUi theme) or show read-only information.
import { Gauge, Keyboard, Lock, Monitor, Moon, Palette, Play, Sparkles, Sun, Volume2, VolumeX, Wifi } from "lucide-react";
import { useQuery } from "@tanstack/react-query";

import { useAuth } from "../api/auth";
import { useTelemetry } from "../api/telemetry";
import { BRANDING } from "../branding";
import { Button } from "../components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card";
import { Kbd } from "../design-system/Field";
import { Slider } from "../design-system/Slider";
import { Switch } from "../design-system/Switch";
import { accentDef } from "../design-system/tokens";
import { apiBase } from "../lib/config";
import { cn } from "../lib/utils";
import { ALARM_MIN_VOLUME, effectiveQuality, usePrefs, type QualityChoice, type SoundCategory } from "../prefs";
import { sfx, sound, type SoundId } from "../sound/engine";
import { useUi } from "../store";
import { QUALITY, webglAvailable } from "../three/quality";

function Row({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-6 border-b border-border/60 py-3 last:border-0">
      <div>
        <div className="text-sm font-medium">{label}</div>
        {hint && <div className="mt-0.5 max-w-lg text-xs text-muted">{hint}</div>}
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  );
}

export function GeneralSection() {
  const user = useAuth((s) => s.user);
  const replay = () => {
    usePrefs.setState({ splashSeen: false });
  };
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>Station</CardTitle>
        </CardHeader>
        <CardContent className="pt-1">
          <Row label="Product" hint="White-label branding (src/branding.ts)">
            <span className="text-sm">{BRANDING.productName}</span>
          </Row>
          <Row label="Site">
            <span className="text-sm">{BRANDING.siteName}</span>
          </Row>
          <Row label="Signed in as">
            <span className="text-sm">
              {user?.username} <span className="capitalize text-muted">({user?.role})</span>
            </span>
          </Row>
          <Row label="Boot animation" hint="Plays once per start of the app; replay it to show the station to visitors.">
            <Button size="sm" onClick={replay}>
              <Play className="h-4 w-4" aria-hidden /> Replay
            </Button>
          </Row>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Keyboard</CardTitle>
          <Keyboard className="h-4 w-4 text-muted" aria-hidden />
        </CardHeader>
        <CardContent className="grid gap-2 pt-1 text-sm sm:grid-cols-2">
          {[
            [["Ctrl", "K"], "Search and commands"],
            [["Space"], "Pause / resume the selected AGV"],
            [["Esc"], "Soft E-stop the selected AGV"],
            [["W", "A", "S", "D"], "Manual drive: move (hold)"],
            [["Q", "E"], "Manual drive: rotate (hold)"],
            [["Ctrl", "Z"], "Route editor: undo"],
          ].map(([keys, what]) => (
            <div key={what as string} className="flex items-center gap-3">
              <span className="flex gap-1">
                {(keys as string[]).map((k) => (
                  <Kbd key={k}>{k}</Kbd>
                ))}
              </span>
              <span className="text-muted">{what as string}</span>
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  );
}

function ThemePreview({ dark }: { dark: boolean }) {
  return (
    <div className={cn("h-24 w-full overflow-hidden rounded-lg border", dark ? "border-white/10 bg-[#070a0f]" : "border-black/10 bg-[#e9eef5]")} aria-hidden>
      <div className={cn("h-3", dark ? "bg-[#111824]" : "bg-white")} />
      <div className="flex gap-1.5 p-2">
        <div className={cn("h-16 w-4 rounded", dark ? "bg-[#111824]" : "bg-white")} />
        <div className="grid grow grid-cols-3 gap-1.5">
          {[0, 1, 2].map((i) => (
            <div key={i} className={cn("h-7 rounded", dark ? "bg-[#1b2434]" : "bg-white")}>
              <div className="m-1 h-1.5 w-6 rounded-full bg-accent" />
            </div>
          ))}
          <div className={cn("col-span-3 h-7 rounded", dark ? "bg-[#1b2434]" : "bg-white")} />
        </div>
      </div>
    </div>
  );
}

export function AppearanceSection() {
  const theme = useUi((s) => s.theme);
  const toggleTheme = useUi((s) => s.toggleTheme);
  const accent = usePrefs((s) => s.accent);
  const setAccent = usePrefs((s) => s.setAccent);
  const reduce = usePrefs((s) => s.reduceMotion);
  const setReduce = usePrefs((s) => s.setReduceMotion);
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>Theme</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-3 pt-1 sm:grid-cols-2">
          {(["dark", "light"] as const).map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => t !== theme && toggleTheme()}
              aria-pressed={theme === t}
              data-sfx="tick"
              className={cn("rounded-xl border p-3 text-left transition-[border-color,box-shadow]", theme === t ? "border-accent glow-accent" : "border-border hover:border-border-strong")}
            >
              <ThemePreview dark={t === "dark"} />
              <div className="mt-2 flex items-center gap-2 text-sm font-medium">
                {t === "dark" ? <Moon className="h-4 w-4" aria-hidden /> : <Sun className="h-4 w-4" aria-hidden />}
                {t === "dark" ? "Dark (control room)" : "Light (bright factory floor)"}
              </div>
            </button>
          ))}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Accent colour</CardTitle>
          <Palette className="h-4 w-4 text-muted" aria-hidden />
        </CardHeader>
        <CardContent className="pt-1">
          {BRANDING.lockAccent ? (
            <p className="text-sm text-muted">The accent is fixed by this site's branding.</p>
          ) : (
            <div className="flex flex-wrap gap-3" role="radiogroup" aria-label="Accent colour">
              {Object.entries(BRANDING.accents).map(([id, a]) => (
                <button
                  key={id}
                  type="button"
                  role="radio"
                  aria-checked={accent === id}
                  onClick={() => setAccent(id)}
                  data-sfx="tick"
                  className={cn("flex items-center gap-2 rounded-xl border px-3 py-2 text-sm", accent === id ? "border-accent glow-accent" : "border-border hover:border-border-strong")}
                >
                  <span className="h-6 w-6 rounded-full" style={{ background: `linear-gradient(135deg, ${theme === "dark" ? a.dark : a.light}, ${a.secondary})` }} aria-hidden />
                  {a.label}
                </button>
              ))}
            </div>
          )}
          <div className="mt-4 flex items-center gap-3 rounded-xl border border-border bg-panel-2/50 p-3" aria-label="Preview">
            <Button variant="primary" size="sm">
              Primary action
            </Button>
            <Button size="sm">Secondary</Button>
            <span className="h-2 w-24 rounded-full bg-gradient-to-r from-accent-2 to-accent" aria-hidden />
            <span className="text-sm text-accent-strong">{accentDef(accent).label}</span>
          </div>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Motion</CardTitle>
          <Sparkles className="h-4 w-4 text-muted" aria-hidden />
        </CardHeader>
        <CardContent className="pt-1">
          <Row label="Reduce motion" hint="Turns off non-essential animation and the 3D idle animations. The operating system setting is always honoured as well. Alarms and E-stop indications stay visible.">
            <Switch checked={reduce} onChange={setReduce} label="Reduce motion" />
          </Row>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Branding</CardTitle>
        </CardHeader>
        <CardContent className="flex items-center gap-4 pt-1">
          <img src={BRANDING.logoUrl} alt="Logo" className="h-14 w-14" />
          <div className="text-sm">
            <div className="font-semibold">{BRANDING.wordmark.title}</div>
            <div className="text-muted">{BRANDING.wordmark.tagline}</div>
            <div className="mt-1 text-xs text-subtle">Product name, logo, accent and splash wordmark come from one file per client: src/branding.ts and src/assets/brand/.</div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

const CATEGORY: { id: SoundCategory; label: string; hint: string; samples: { id: SoundId; label: string }[] }[] = [
  {
    id: "interface",
    label: "Interface",
    hint: "Clicks, panels, sign-in, commands. Anyone can mute these.",
    samples: [
      { id: "tick", label: "Tick" },
      { id: "whoosh", label: "Panel" },
      { id: "startup", label: "Startup" },
      { id: "login", label: "Sign-in" },
      { id: "command", label: "Command sent" },
      { id: "confirm", label: "Confirmed" },
    ],
  },
  {
    id: "notifications",
    label: "Notifications",
    hint: "Missions, AGVs connecting / disconnecting, warnings. Anyone can mute these.",
    samples: [
      { id: "missionStart", label: "Mission started" },
      { id: "missionDone", label: "Mission done" },
      { id: "connected", label: "AGV connected" },
      { id: "disconnected", label: "AGV lost" },
      { id: "warning", label: "Warning" },
    ],
  },
  {
    id: "alarms",
    label: "Alarms",
    hint: `Critical alarm (repeats until acknowledged), E-stop and STOP ALL. They can be lowered to ${Math.round(ALARM_MIN_VOLUME * 100)} % but never muted, and only an admin changes them.`,
    samples: [
      { id: "critical", label: "Critical alarm" },
      { id: "estop", label: "E-stop" },
      { id: "stopAll", label: "STOP ALL" },
    ],
  },
];

export function SoundSection() {
  const s = usePrefs((p) => p.sound);
  const setMaster = usePrefs((p) => p.setMaster);
  const setVolume = usePrefs((p) => p.setVolume);
  const setMuted = usePrefs((p) => p.setMuted);
  const admin = useAuth((a) => a.user?.role === "admin");
  const play = (id: SoundId) => {
    sound.unlock();
    sfx(id);
  };
  return (
    <div className="space-y-4">
      {!sound.available && <p className="rounded-lg border border-st-warning/40 bg-st-warning/10 p-3 text-sm text-st-warning">This window has no audio output (Web Audio unavailable).</p>}
      <Card>
        <CardHeader>
          <CardTitle>Master volume</CardTitle>
          <Volume2 className="h-4 w-4 text-muted" aria-hidden />
        </CardHeader>
        <CardContent className="flex items-center gap-4 pt-1">
          <Slider label="Master volume" value={Math.round(s.master * 100)} min={0} max={100} step={5} onChange={(v) => setMaster(v / 100)} />
          <span className="w-12 text-right font-mono text-sm">{Math.round(s.master * 100)} %</span>
        </CardContent>
      </Card>
      {CATEGORY.map((c) => {
        const locked = c.id === "alarms" && !admin;
        const value = Math.round(s.volume[c.id] * 100);
        return (
          <Card key={c.id}>
            <CardHeader>
              <CardTitle>{c.label}</CardTitle>
              {c.id === "alarms" ? (
                <span className="flex items-center gap-1 text-xs text-muted">
                  <Lock className="h-3.5 w-3.5" aria-hidden /> {admin ? "admin" : "admin only"}
                </span>
              ) : (
                <Switch checked={!s.muted[c.id]} onChange={(on) => setMuted(c.id as "interface" | "notifications", !on)} label={`${c.label} sounds on`} />
              )}
            </CardHeader>
            <CardContent className="space-y-3 pt-1">
              <p className="text-xs text-muted">{c.hint}</p>
              <div className="flex items-center gap-4">
                {c.id !== "alarms" && s.muted[c.id] ? <VolumeX className="h-4 w-4 text-muted" aria-hidden /> : <Volume2 className="h-4 w-4 text-muted" aria-hidden />}
                <Slider
                  label={`${c.label} volume`}
                  value={value}
                  min={c.id === "alarms" ? Math.round(ALARM_MIN_VOLUME * 100) : 0}
                  max={100}
                  step={5}
                  disabled={locked || (c.id !== "alarms" && s.muted[c.id])}
                  onChange={(v) => setVolume(c.id, v / 100)}
                />
                <span className="w-12 text-right font-mono text-sm">{value} %</span>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {c.samples.map((x) => (
                  <Button key={x.id} size="sm" sfx={false} onClick={() => play(x.id)}>
                    <Play className="h-3.5 w-3.5" aria-hidden /> {x.label}
                  </Button>
                ))}
              </div>
            </CardContent>
          </Card>
        );
      })}
    </div>
  );
}

const QUALITY_TEXT: Record<QualityChoice, { title: string; text: string }> = {
  auto: { title: "Auto", text: "Picked from this computer's graphics on first run." },
  high: { title: "High", text: "Soft shadows, bloom, anti-aliasing, particles, full resolution. For dedicated graphics." },
  balanced: { title: "Balanced", text: "Shadows (updated at 20 Hz) and bloom at half resolution. 60 fps on integrated graphics." },
  performance: { title: "Performance", text: "No postprocessing, shadows or particles. For old or busy machines and remote desktops." },
};

export function QualitySection() {
  const choice = usePrefs((s) => s.quality);
  const detected = usePrefs((s) => s.detectedQuality);
  const setQuality = usePrefs((s) => s.setQuality);
  const eff = effectiveQuality(choice, detected);
  const gl = webglAvailable();
  return (
    <div className="space-y-4">
      {!gl && <p className="rounded-lg border border-st-warning/40 bg-st-warning/10 p-3 text-sm text-st-warning">WebGL is not available here: the 3D views fall back to the 2D map automatically.</p>}
      <Card>
        <CardHeader>
          <CardTitle>3D quality</CardTitle>
          <Gauge className="h-4 w-4 text-muted" aria-hidden />
        </CardHeader>
        <CardContent className="grid gap-3 pt-1 sm:grid-cols-2" role="radiogroup" aria-label="3D quality">
          {(Object.keys(QUALITY_TEXT) as QualityChoice[]).map((q) => (
            <button
              key={q}
              type="button"
              role="radio"
              aria-checked={choice === q}
              onClick={() => setQuality(q)}
              data-sfx="tick"
              className={cn("rounded-xl border p-4 text-left transition-[border-color,box-shadow]", choice === q ? "border-accent glow-accent" : "border-border hover:border-border-strong")}
            >
              <div className="flex items-center justify-between">
                <span className="font-semibold">{QUALITY_TEXT[q].title}</span>
                {q === "auto" && <span className="rounded-full bg-panel-2 px-2 py-0.5 text-xs capitalize text-muted">detected: {detected ?? "–"}</span>}
              </div>
              <p className="mt-1 text-xs leading-relaxed text-muted">{QUALITY_TEXT[q].text}</p>
            </button>
          ))}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>In effect</CardTitle>
          <Monitor className="h-4 w-4 text-muted" aria-hidden />
        </CardHeader>
        <CardContent className="grid grid-cols-2 gap-2 pt-1 text-sm sm:grid-cols-4">
          {[
            ["Preset", eff],
            ["Shadows", QUALITY[eff].shadows ? "on" : "off"],
            ["Postprocessing", QUALITY[eff].postprocessing ? "on" : "off"],
            ["Particles", QUALITY[eff].particles ? "on" : "off"],
            ["Max pixel ratio", String(QUALITY[eff].dpr)],
            ["Anti-aliasing", QUALITY[eff].antialias ? "MSAA" : "off"],
            ["Reflections", QUALITY[eff].envLights ? "on" : "off"],
            ["WebGL", gl ? "available" : "missing"],
          ].map(([k, v]) => (
            <div key={k} className="rounded-lg border border-border bg-panel-2/50 px-3 py-2">
              <div className="text-xs text-muted">{k}</div>
              <div className="font-mono capitalize">{v}</div>
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  );
}

export function NetworkSection() {
  const connection = useTelemetry((s) => s.connection);
  const cfg = useTelemetry((s) => s.config);
  const health = useQuery({
    queryKey: ["health"],
    queryFn: async () => (await fetch(`${apiBase()}/api/v1/health`)).json() as Promise<{ ok: boolean; version: string; agvs_known: number; ws_clients: number }>,
    refetchInterval: 5000,
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Backend and fleet network</CardTitle>
        <Wifi className="h-4 w-4 text-muted" aria-hidden />
      </CardHeader>
      <CardContent className="pt-1">
        <Row label="Backend" hint="This station talks only to its local backend; the backend reaches the AGVs over Zenoh.">
          <span className="font-mono text-sm">{apiBase()}</span>
        </Row>
        <Row label="Live link">
          <span className={cn("text-sm", connection === "open" ? "text-st-running" : "text-st-warning")}>{connection}</span>
        </Row>
        <Row label="Backend version">
          <span className="font-mono text-sm">{health.data?.version ?? "–"}</span>
        </Row>
        <Row label="AGVs known / clients">
          <span className="font-mono text-sm">
            {health.data?.agvs_known ?? "–"} / {health.data?.ws_clients ?? "–"}
          </span>
        </Row>
        <Row label="Telemetry" hint="Set in the backend configuration (fcs_server.toml).">
          <span className="font-mono text-sm">
            {cfg.telemetry_hz} Hz · stale {cfg.stale_after_s} s · offline {cfg.offline_timeout_s} s
          </span>
        </Row>
        <Row label="LAN access" hint="Browsers on other PCs can use this station when the backend listens on the LAN (bind_host = 0.0.0.0 in fcs_server.toml, admin, backend restart).">
          <span className="text-sm text-muted">backend setting</span>
        </Row>
      </CardContent>
    </Card>
  );
}
