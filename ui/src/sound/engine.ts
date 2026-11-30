// Sound design (UI Transformation, UI.3): an original palette synthesised with the Web Audio API (no audio files, no
// third-party samples). Soft, short and quiet by default; a premium "instrument panel" character.
//
// Categories: interface (ticks, whooshes, login, command sent) and notifications (missions, link changes, warnings)
// can be muted; alarms (critical alarm, E-stop, STOP ALL) can only be lowered to ALARM_MIN_VOLUME, and only an admin
// changes that (Settings > Sound). Repeated sounds are debounced and at most MAX_VOICES play at once.
import { ALARM_MIN_VOLUME, usePrefs, type SoundCategory } from "../prefs";

export type SoundId =
  | "tick"
  | "whoosh"
  | "startup"
  | "login"
  | "command"
  | "confirm"
  | "missionStart"
  | "missionDone"
  | "connected"
  | "disconnected"
  | "warning"
  | "critical"
  | "estop"
  | "stopAll";

const CATEGORY: Record<SoundId, SoundCategory> = {
  tick: "interface",
  whoosh: "interface",
  startup: "interface",
  login: "interface",
  command: "interface",
  confirm: "interface",
  missionStart: "notifications",
  missionDone: "notifications",
  connected: "notifications",
  disconnected: "notifications",
  warning: "notifications",
  critical: "alarms",
  estop: "alarms",
  stopAll: "alarms",
};

/** Minimum gap between two plays of the same sound (ms). */
const DEBOUNCE_MS: Partial<Record<SoundId, number>> = { tick: 45, whoosh: 120, critical: 1500, estop: 1200 };
const DEFAULT_DEBOUNCE_MS = 350;
const MAX_VOICES = 4;
const PRIORITY: ReadonlySet<SoundId> = new Set(["critical", "estop", "stopAll"]);
/** Critical alarms repeat until acknowledged. */
export const CRITICAL_REPEAT_MS = 2600;

type Voice = { end: number };

class SoundEngine {
  private ctx: AudioContext | null = null;
  private master: GainNode | null = null;
  private bus: Partial<Record<SoundCategory, GainNode>> = {};
  private last = new Map<SoundId, number>();
  private voices: Voice[] = [];
  private criticalTimer: ReturnType<typeof setInterval> | null = null;
  private unsub: (() => void) | null = null;

  /** Audio needs a user gesture in browsers; call from any gesture (done by installGlobalSounds). */
  unlock(): void {
    const ctx = this.ensure();
    if (ctx?.state === "suspended") void ctx.resume().catch(() => undefined);
  }

  get available(): boolean {
    return typeof window !== "undefined" && typeof window.AudioContext === "function";
  }

  private ensure(): AudioContext | null {
    if (this.ctx) return this.ctx;
    if (!this.available) return null;
    try {
      const ctx = new AudioContext({ latencyHint: "interactive" });
      const master = ctx.createGain();
      // Gentle bus compressor: keeps several sounds from summing into harsh peaks.
      const comp = ctx.createDynamicsCompressor();
      comp.threshold.value = -18;
      comp.ratio.value = 4;
      master.connect(comp).connect(ctx.destination);
      for (const c of ["interface", "notifications", "alarms"] as const) {
        const g = ctx.createGain();
        g.connect(master);
        this.bus[c] = g;
      }
      this.ctx = ctx;
      this.master = master;
      this.applyVolumes();
      this.unsub = usePrefs.subscribe(() => this.applyVolumes());
      return ctx;
    } catch {
      return null;
    }
  }

  private applyVolumes(): void {
    if (!this.ctx || !this.master) return;
    const s = usePrefs.getState().sound;
    // Master scales interface + notifications fully; alarms keep at least ALARM_MIN_VOLUME whatever master is.
    this.master.gain.value = 1;
    const set = (c: SoundCategory, v: number) => this.bus[c]?.gain.setTargetAtTime(v, this.ctx?.currentTime ?? 0, 0.02);
    set("interface", s.muted.interface ? 0 : s.master * s.volume.interface);
    set("notifications", s.muted.notifications ? 0 : s.master * s.volume.notifications);
    set("alarms", Math.max(ALARM_MIN_VOLUME, s.volume.alarms * Math.max(s.master, ALARM_MIN_VOLUME)));
  }

  play(id: SoundId): void {
    const ctx = this.ensure();
    if (!ctx || ctx.state !== "running") return;
    const now = performance.now();
    const gap = DEBOUNCE_MS[id] ?? DEFAULT_DEBOUNCE_MS;
    if (now - (this.last.get(id) ?? -Infinity) < gap) return;
    this.voices = this.voices.filter((v) => v.end > now);
    if (this.voices.length >= MAX_VOICES && !PRIORITY.has(id)) return;
    this.last.set(id, now);
    const out = this.bus[CATEGORY[id]];
    if (!out) return;
    const dur = SYNTH[id](ctx, out, ctx.currentTime + 0.005);
    this.voices.push({ end: now + dur * 1000 });
  }

  /** Repeats the critical alarm while `on` (until every critical alarm is acknowledged). */
  setCritical(on: boolean): void {
    if (on && !this.criticalTimer) {
      this.play("critical");
      this.criticalTimer = setInterval(() => this.play("critical"), CRITICAL_REPEAT_MS);
    } else if (!on && this.criticalTimer) {
      clearInterval(this.criticalTimer);
      this.criticalTimer = null;
    }
  }

  dispose(): void {
    this.setCritical(false);
    this.unsub?.();
    void this.ctx?.close().catch(() => undefined);
    this.ctx = null;
  }
}

// --- synthesis helpers -------------------------------------------------------------------------------------------

function env(ctx: AudioContext, out: AudioNode, t: number, attack: number, hold: number, release: number, peak: number): GainNode {
  const g = ctx.createGain();
  g.gain.setValueAtTime(0.0001, t);
  g.gain.exponentialRampToValueAtTime(peak, t + attack);
  g.gain.setValueAtTime(peak, t + attack + hold);
  g.gain.exponentialRampToValueAtTime(0.0001, t + attack + hold + release);
  g.connect(out);
  return g;
}

function tone(ctx: AudioContext, out: AudioNode, t: number, freq: number, dur: number, opts: { type?: OscillatorType; peak?: number; attack?: number; glideTo?: number; detune?: number } = {}): void {
  const { type = "sine", peak = 0.2, attack = 0.008, glideTo, detune = 0 } = opts;
  const g = env(ctx, out, t, attack, Math.max(0, dur * 0.25), dur * 0.75, peak);
  const o = ctx.createOscillator();
  o.type = type;
  o.frequency.setValueAtTime(freq, t);
  o.detune.value = detune;
  if (glideTo) o.frequency.exponentialRampToValueAtTime(glideTo, t + dur);
  o.connect(g);
  o.start(t);
  o.stop(t + attack + dur + 0.05);
}

/** Soft bell: sine with a quiet octave partial. */
function bell(ctx: AudioContext, out: AudioNode, t: number, freq: number, dur: number, peak = 0.16): void {
  tone(ctx, out, t, freq, dur, { peak, attack: 0.004 });
  tone(ctx, out, t, freq * 2.01, dur * 0.6, { peak: peak * 0.25, attack: 0.004 });
}

function noise(ctx: AudioContext, out: AudioNode, t: number, dur: number, from: number, to: number, peak: number): void {
  const len = Math.ceil(ctx.sampleRate * dur);
  const buf = ctx.createBuffer(1, len, ctx.sampleRate);
  const data = buf.getChannelData(0);
  for (let i = 0; i < len; i++) data[i] = Math.random() * 2 - 1;
  const src = ctx.createBufferSource();
  src.buffer = buf;
  const f = ctx.createBiquadFilter();
  f.type = "bandpass";
  f.Q.value = 1.2;
  f.frequency.setValueAtTime(from, t);
  f.frequency.exponentialRampToValueAtTime(to, t + dur);
  const g = env(ctx, out, t, dur * 0.4, 0, dur * 0.6, peak);
  src.connect(f).connect(g);
  src.start(t);
  src.stop(t + dur + 0.02);
}

// Each returns its duration in seconds.
const SYNTH: Record<SoundId, (ctx: AudioContext, out: AudioNode, t: number) => number> = {
  tick: (c, o, t) => {
    tone(c, o, t, 2400, 0.03, { peak: 0.06, attack: 0.002 });
    return 0.05;
  },
  whoosh: (c, o, t) => {
    noise(c, o, t, 0.22, 500, 2600, 0.05);
    return 0.25;
  },
  startup: (c, o, t) => {
    // Rising A-major-9 shimmer with a warm pad underneath.
    [220, 330, 440, 554.37, 659.25, 830.61].forEach((f, i) => bell(c, o, t + i * 0.11, f, 1.6 - i * 0.12, 0.09));
    tone(c, o, t, 110, 2.2, { type: "triangle", peak: 0.06, attack: 0.4 });
    noise(c, o, t + 0.1, 1.2, 3000, 9000, 0.012);
    return 2.4;
  },
  login: (c, o, t) => {
    bell(c, o, t, 659.25, 0.5, 0.12);
    bell(c, o, t + 0.12, 987.77, 0.8, 0.12);
    return 1;
  },
  command: (c, o, t) => {
    tone(c, o, t, 1320, 0.05, { peak: 0.08 });
    tone(c, o, t + 0.06, 1760, 0.06, { peak: 0.07 });
    return 0.15;
  },
  confirm: (c, o, t) => {
    bell(c, o, t, 880, 0.25, 0.1);
    bell(c, o, t + 0.09, 1108.73, 0.35, 0.1);
    return 0.5;
  },
  missionStart: (c, o, t) => {
    [523.25, 659.25, 783.99].forEach((f, i) => bell(c, o, t + i * 0.09, f, 0.45, 0.11));
    return 0.7;
  },
  missionDone: (c, o, t) => {
    [783.99, 659.25, 1046.5].forEach((f) => bell(c, o, t, f, 1.1, 0.07));
    bell(c, o, t + 0.15, 1318.5, 0.9, 0.06);
    return 1.3;
  },
  connected: (c, o, t) => {
    tone(c, o, t, 600, 0.18, { peak: 0.09, glideTo: 1200 });
    bell(c, o, t + 0.16, 1200, 0.3, 0.06);
    return 0.5;
  },
  disconnected: (c, o, t) => {
    tone(c, o, t, 900, 0.3, { peak: 0.09, glideTo: 380, type: "triangle" });
    return 0.4;
  },
  warning: (c, o, t) => {
    tone(c, o, t, 880, 0.18, { type: "triangle", peak: 0.14 });
    tone(c, o, t + 0.22, 698.46, 0.26, { type: "triangle", peak: 0.14 });
    return 0.55;
  },
  critical: (c, o, t) => {
    // Distinct two-tone alarm, slightly buzzy (filtered square), three pulses.
    const f = c.createBiquadFilter();
    f.type = "lowpass";
    f.frequency.value = 2400;
    f.connect(o);
    for (let i = 0; i < 3; i++) {
      tone(c, f, t + i * 0.3, 988, 0.13, { type: "square", peak: 0.12, attack: 0.004 });
      tone(c, f, t + i * 0.3 + 0.15, 740, 0.13, { type: "square", peak: 0.12, attack: 0.004 });
    }
    return 0.95;
  },
  estop: (c, o, t) => {
    // Unmistakable: a low pulsing sawtooth "klaxon" falling in pitch, under a sharp high strike. Unlike every other sound.
    const f = c.createBiquadFilter();
    f.type = "lowpass";
    f.frequency.value = 1600;
    f.connect(o);
    for (let i = 0; i < 4; i++) tone(c, f, t + i * 0.22, 330 - i * 30, 0.17, { type: "sawtooth", peak: 0.2, attack: 0.005, glideTo: 250 - i * 25 });
    tone(c, o, t, 1975.5, 0.12, { type: "square", peak: 0.06 });
    return 1.0;
  },
  stopAll: (c, o, t) => {
    tone(c, o, t, 196, 0.5, { type: "sawtooth", peak: 0.16, glideTo: 98 });
    tone(c, o, t, 392, 0.35, { type: "square", peak: 0.05, glideTo: 196 });
    noise(c, o, t, 0.25, 200, 80, 0.12);
    return 0.6;
  },
};

export const sound = new SoundEngine();

/** Play a sound of the palette (no-op without Web Audio, e.g. in tests). */
export function sfx(id: SoundId): void {
  sound.play(id);
}

/** Unlocks audio on the first gesture and plays the UI tick for controls marked data-sfx="tick". */
export function installGlobalSounds(): () => void {
  const onDown = (e: PointerEvent) => {
    sound.unlock();
    const el = (e.target as Element | null)?.closest("[data-sfx]");
    if (el && !(el as HTMLButtonElement).disabled && el.getAttribute("data-sfx") === "tick") sfx("tick");
  };
  const onKey = () => sound.unlock();
  window.addEventListener("pointerdown", onDown, { capture: true });
  window.addEventListener("keydown", onKey, { capture: true, once: true });
  return () => {
    window.removeEventListener("pointerdown", onDown, { capture: true });
    window.removeEventListener("keydown", onKey, { capture: true });
  };
}
