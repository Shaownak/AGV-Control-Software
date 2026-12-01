// Command palette (Ctrl+K): jump to any AGV or screen, or run an action. Keyboard first (arrows, Enter, Esc).
import { Bot, CornerDownLeft, Moon, OctagonX, Pause, Play, Search, Sparkles, Volume2, type LucideIcon } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useMemo, useRef, useState } from "react";

import { ApiError } from "../api/client";
import { stopAll } from "../api/queries";
import { useAgvRoster, useTelemetry } from "../api/telemetry";
import { DEV_ITEMS, ITEMS } from "../components/NavRail";
import { Kbd } from "../design-system/Field";
import { MOTION } from "../design-system/tokens";
import { runCommand } from "../hooks";
import { cn } from "../lib/utils";
import { usePrefs } from "../prefs";
import { sfx } from "../sound/engine";
import { toast, useUi } from "../store";

export interface PaletteItem {
  id: string;
  group: "AGVs" | "Screens" | "Actions";
  label: string;
  hint?: string;
  icon: LucideIcon;
  keywords?: string;
  danger?: boolean;
  run: () => void;
}

/** Simple subsequence score: all query chars in order; earlier and contiguous matches score higher. */
export function score(query: string, text: string): number {
  const q = query.trim().toLowerCase();
  if (!q) return 1;
  const t = text.toLowerCase();
  const idx = t.indexOf(q);
  if (idx >= 0) return 100 - idx;
  let ti = 0;
  let s = 0;
  for (const ch of q) {
    const found = t.indexOf(ch, ti);
    if (found < 0) return 0;
    s += found === ti ? 3 : 1;
    ti = found + 1;
  }
  return s;
}

export function CommandPalette() {
  const open = useUi((s) => s.paletteOpen);
  const setOpen = useUi((s) => s.setPalette);
  const [q, setQ] = useState("");
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const roster = useAgvRoster();

  // Ctrl+K / Cmd+K anywhere toggles the palette.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen(!useUi.getState().paletteOpen);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setOpen]);

  useEffect(() => {
    if (open) {
      sfx("whoosh");
      requestAnimationFrame(() => input.current?.focus());
    }
  }, [open]);
  const close = (next: boolean) => {
    if (!next) {
      setQ("");
      setActive(0);
    }
    setOpen(next);
  };

  const items = useMemo<PaletteItem[]>(() => {
    const ui = useUi.getState();
    const close = () => {
      setQ("");
      setActive(0);
      setOpen(false);
    };
    const agvItems: PaletteItem[] = roster.map((a) => ({
      id: `agv-${a.agv_id}`,
      group: "AGVs",
      label: a.name,
      hint: a.online ? "Open AGV detail" : "Offline",
      icon: Bot,
      keywords: `agv ${a.agv_id}`,
      run: () => {
        ui.select(a.agv_id);
        ui.setScreen("agv");
        close();
      },
    }));
    const screenItems: PaletteItem[] = [...ITEMS, ...DEV_ITEMS].map((i) => ({
      id: `screen-${i.screen}`,
      group: "Screens",
      label: i.label,
      hint: i.hint,
      icon: i.icon,
      run: () => {
        ui.setScreen(i.screen);
        close();
      },
    }));
    const selected = () => {
      const id = useUi.getState().selected;
      return id != null ? useTelemetry.getState().agvs[id] : undefined;
    };
    const actions: PaletteItem[] = [
      {
        id: "stop-all",
        group: "Actions",
        label: "STOP ALL AGVs",
        hint: "Soft E-stop every AGV (latched)",
        icon: OctagonX,
        danger: true,
        keywords: "emergency estop halt",
        run: () => {
          const req = stopAll();
          close();
          sfx("stopAll");
          void req
            .then(() => toast.ok("STOP ALL sent: every AGV is soft E-stopped (latched)."))
            .catch((err: unknown) => toast.error(`STOP ALL failed: ${err instanceof ApiError ? err.detail : String(err)}. Use the hardware E-stops.`));
        },
      },
      {
        id: "pause",
        group: "Actions",
        label: "Pause selected AGV",
        icon: Pause,
        run: () => {
          const a = selected();
          close();
          if (a) void runCommand({ agvId: a.agv_id, command: "pause" }, `${a.name}: paused`);
          else toast.info("Select an AGV first.");
        },
      },
      {
        id: "resume",
        group: "Actions",
        label: "Resume selected AGV",
        icon: Play,
        run: () => {
          const a = selected();
          close();
          if (a) void runCommand({ agvId: a.agv_id, command: "resume" }, `${a.name}: resumed`);
          else toast.info("Select an AGV first.");
        },
      },
      {
        id: "theme",
        group: "Actions",
        label: "Toggle light / dark theme",
        icon: Moon,
        run: () => {
          ui.toggleTheme();
          close();
        },
      },
      {
        id: "motion",
        group: "Actions",
        label: "Toggle reduce motion",
        icon: Sparkles,
        run: () => {
          const p = usePrefs.getState();
          p.setReduceMotion(!p.reduceMotion);
          close();
        },
      },
      {
        id: "sound",
        group: "Actions",
        label: "Sound settings",
        icon: Volume2,
        run: () => {
          ui.setScreen("settings");
          close();
        },
      },
    ];
    return [...agvItems, ...screenItems, ...actions];
  }, [roster, setOpen]);

  const results = useMemo(() => {
    return items
      .map((it) => ({ it, s: Math.max(score(q, it.label), score(q, `${it.keywords ?? ""} ${it.hint ?? ""}`) * 0.5) }))
      .filter((r) => r.s > 0)
      .sort((a, b) => (q ? b.s - a.s : 0))
      .map((r) => r.it)
      .slice(0, 40);
  }, [items, q]);

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((a) => Math.min(results.length - 1, a + 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((a) => Math.max(0, a - 1));
    } else if (e.key === "Enter") {
      e.preventDefault();
      results[active]?.run();
    } else if (e.key === "Escape") {
      e.preventDefault();
      close(false);
    }
  };

  return (
    // The palette opens below the title + command bar (104 px, z 80 with STOP ALL), never behind it.
    <AnimatePresence>
      {open && (
        <div className="fixed inset-0 z-[70] flex items-start justify-center pt-[max(12vh,8rem)]">
          <motion.div
            className="absolute inset-0 bg-black/50 backdrop-blur-sm"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0, transition: { duration: MOTION.fast } }}
            onClick={() => close(false)}
            aria-hidden
          />
          <motion.div
            role="dialog"
            aria-modal="true"
            aria-label="Command palette"
            className="glass-3 relative w-[640px] max-w-[92vw] overflow-hidden rounded-2xl"
            initial={{ opacity: 0, y: -12, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -8, scale: 0.98, transition: { duration: MOTION.fast } }}
            transition={{ duration: MOTION.base, ease: MOTION.ease }}
            onKeyDown={onKey}
          >
            <div className="flex items-center gap-3 border-b border-border px-4">
              <Search className="h-5 w-5 text-muted" aria-hidden />
              <input
                ref={input}
                value={q}
                onChange={(e) => {
                  setQ(e.target.value);
                  setActive(0);
                }}
                placeholder="Search AGVs, screens, actions…"
                aria-label="Search"
                role="combobox"
                aria-expanded="true"
                aria-controls="palette-results"
                aria-activedescendant={results[active] ? `pal-${results[active].id}` : undefined}
                className="h-14 grow !border-0 !bg-transparent text-body !shadow-none !outline-none"
              />
              <Kbd>Esc</Kbd>
            </div>
            <ul id="palette-results" role="listbox" aria-label="Results" className="max-h-[min(50vh,calc(100vh-15rem))] overflow-y-auto p-2">
              {results.length === 0 && <li className="px-3 py-8 text-center text-sm text-muted">Nothing matches “{q}”.</li>}
              {results.map((r, i) => {
                const header = i === 0 || results[i - 1]?.group !== r.group ? r.group : null;
                const Icon = r.icon;
                return (
                  <li key={r.id} role="presentation">
                    {header && <div className="px-3 pb-1 pt-3 text-xs font-medium text-subtle">{header}</div>}
                    <div
                      id={`pal-${r.id}`}
                      role="option"
                      aria-selected={i === active}
                      onMouseMove={() => setActive(i)}
                      onClick={() => r.run()}
                      className={cn(
                        "flex h-11 cursor-pointer items-center gap-3 rounded-lg px-3 text-sm",
                        i === active ? "bg-fg/[0.07] text-fg" : "text-muted",
                        r.danger && "text-st-fault",
                      )}
                    >
                      <Icon className={cn("h-4 w-4", i === active && !r.danger && "text-fg")} aria-hidden />
                      <span className="font-medium text-fg">{r.label}</span>
                      {r.hint && <span className="truncate text-xs text-muted">{r.hint}</span>}
                      {i === active && <CornerDownLeft className="ml-auto h-4 w-4 text-muted" aria-hidden />}
                    </div>
                  </li>
                );
              })}
            </ul>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}
