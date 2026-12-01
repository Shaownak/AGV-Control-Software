// Tuning and calibration (P3.6): per-AGV parameter table with versions and rollback, and the calibration wizards
// (step by step, live plots, proposal -> draft -> save as a new version). Viewing needs any role; saving,
// rolling back and calibrating need engineer (the backend and the AGV check again).
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, CircleCheck, History, Lock, LockOpen, Play, RotateCcw, Save, SkipForward, Square, Undo2 } from "lucide-react";
import { motion } from "motion/react";
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";

import { useCan } from "../api/permissions";
import { ApiError, api } from "../api/client";
import { acquireControl, releaseControl } from "../api/queries";
import { useTelemetry } from "../api/telemetry";
import type { CommandReply } from "../api/types";
import { Button } from "../components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card";
import { queryState } from "../components/ui/state";
import type { components } from "../generated/api";
import { Skeleton } from "../design-system/Skeleton";
import { cn } from "../lib/utils";
import { toast, useUi } from "../store";
import type { Hotspot } from "../three/AgvModel";
import { HOTSPOT_LABEL } from "../three/hotspots";
import { webglAvailable } from "../three/quality";

const AgvViewer = lazy(() => import("../three/AgvViewer").then((m) => ({ default: m.AgvViewer })));
import { AgvPicker } from "./Diagnostics";
import {
  bounds,
  draftErrors,
  formatValue,
  groups,
  inputErrors,
  mergeProposal,
  paramError,
  parseInputs,
  pendingChanges,
  polyline,
  POLL_MS,
  PROCEDURES,
  squareBounds,
  valueOf,
  valuesToSave,
  versionLabel,
  type CalibrationStatus,
  type InputSpec,
  type ParamSpec,
} from "./tuningLogic";

type ParamsOut = components["schemas"]["ParamsOut"];
type VersionInfo = components["schemas"]["ParamVersionInfo"];
const INPUT = "h-8 rounded-md border border-border bg-panel-2 px-2 text-sm text-fg";
const COLORS = ["var(--color-st-idle, #3b82f6)", "var(--color-st-warning, #f59e0b)", "var(--color-st-running, #22c55e)"];

function errorText(err: unknown): string {
  if (err instanceof ApiError) return err.detail;
  return err instanceof Error ? err.message : String(err);
}

// ------------------------------------------------------------------ parameters

export function ParamsCard({ agvId, canEdit, draft, setDraft }: {
  agvId: number;
  canEdit: boolean;
  draft: Record<string, number>;
  setDraft: (d: Record<string, number>) => void;
}) {
  const qc = useQueryClient();
  const catalog = useQuery({ queryKey: ["params-catalog"], queryFn: () => api<ParamSpec[]>("/params/catalog") });
  const current = useQuery({ queryKey: ["params", agvId], queryFn: () => api<ParamsOut>(`/agvs/${agvId}/params`) });
  const versions = useQuery({ queryKey: ["params-versions", agvId], queryFn: () => api<VersionInfo[]>(`/agvs/${agvId}/params/versions`) });
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const specs = catalog.data ?? [];
  const doc = current.data?.params as { params_version?: number; values?: Record<string, number> } | null | undefined;
  const stored = doc?.values ?? {};
  const version = doc?.params_version ?? 0;
  const errors = draftErrors(specs, stored, draft);
  const pending = pendingChanges(specs, stored, draft);
  const dirty = pending.live.length + pending.restart.length > 0;

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["params", agvId] });
    void qc.invalidateQueries({ queryKey: ["params-versions", agvId] });
  };

  const report = (out: ParamsOut, what: string) => {
    const r = out.results?.[String(agvId)];
    const later = out.restart?.length ? `; after restart: ${out.restart.join(", ")}` : "";
    if (r && !r.ok) toast.error(`${what} saved on the PC, AGV: ${r.message}`);
    else toast.ok(`${what}: ${out.live?.length ?? 0} applied now${later}`);
  };

  async function save() {
    if (errors.length) {
      toast.error("fix the values first");
      return;
    }
    setBusy(true);
    try {
      const out = await api<ParamsOut>(`/agvs/${agvId}/params`, {
        method: "PUT",
        body: { values: valuesToSave(specs, stored, draft), note, base_version: version },
      });
      report(out, `v${(out.params as { params_version: number }).params_version}`);
      setDraft({});
      setNote("");
      refresh();
    } catch (err) {
      toast.error(`save: ${errorText(err)}`);
    } finally {
      setBusy(false);
    }
  }

  async function rollback(v: number) {
    setBusy(true);
    try {
      const out = await api<ParamsOut>(`/agvs/${agvId}/params/rollback`, { method: "POST", body: { version: v } });
      report(out, `rollback to v${v}`);
      setDraft({});
      refresh();
    } catch (err) {
      toast.error(`rollback: ${errorText(err)}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="flex min-h-0 flex-col" data-testid="params-card">
      <CardHeader>
        <CardTitle>Parameters</CardTitle>
        <span className="text-xs text-muted">
          {version ? `PC v${version}` : "catalog defaults"}
          {current.isLoading
            ? " · asking the AGV…"
            : current.data?.agv_version != null
              ? ` · on the AGV v${current.data.agv_version}`
              : " · AGV not answering"}
        </span>
      </CardHeader>
      <CardContent className="min-h-0 space-y-3 overflow-y-auto text-sm">
        {queryState(catalog, { what: "the parameter catalog" }) ?? queryState(current, { what: "the parameters of this AGV" })}
        {groups(specs).map(([group, list]) => (
          <section key={group}>
            <h3 className="mb-1 text-xs font-semibold uppercase text-muted">{group.replace("_", " ")}</h3>
            <table className="w-full table-fixed">
              <colgroup>
                <col className="w-[42%]" />
                <col className="w-[34%]" />
                <col className="w-[10%]" />
                <col />
              </colgroup>
              <tbody>
                {list.map((s) => {
                  const v = valueOf(s, stored, draft);
                  const err = paramError(s, v);
                  const changed = s.name in draft && draft[s.name] !== (stored[s.name] ?? s.default);
                  return (
                    <tr key={s.name} className="border-t border-border" title={s.description}>
                      <td className="py-1 pr-2">
                        <span className={cn(changed && "font-semibold text-st-warning")}>{s.name.split(".").slice(1).join(".")}</span>
                        {s.hardware_todo && <span className="ml-1 text-xs text-muted">(TODO hardware)</span>}
                      </td>
                      <td className="py-1">
                        <input
                          className={cn(INPUT, "w-28", err && "border-st-fault")}
                          type="number"
                          step="any"
                          value={Number.isFinite(v) ? v : ""}
                          disabled={!canEdit}
                          aria-label={s.name}
                          onChange={(e) => setDraft({ ...draft, [s.name]: e.target.value === "" ? NaN : Number(e.target.value) })}
                        />
                        <span className="ml-1 text-xs text-muted">{s.unit}</span>
                      </td>
                      <td className="py-1 text-xs">
                        <span className={s.live ? "text-st-running" : "text-muted"}>{s.live ? "live" : "restart"}</span>
                      </td>
                      <td className="py-1 text-xs text-st-fault">{err}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </section>
        ))}
        <div className="flex flex-wrap items-center gap-2 border-t border-border pt-2">
          <input className={cn(INPUT, "grow")} placeholder="note (what changed and why)" value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} disabled={!canEdit} aria-label="version note" />
          <Button variant="primary" onClick={() => void save()} disabled={!canEdit || busy || !dirty || errors.length > 0}>
            <Save className="h-4 w-4" aria-hidden /> Save as v{version + 1}
          </Button>
          {dirty && <Button variant="ghost" onClick={() => setDraft({})}><Undo2 className="h-4 w-4" aria-hidden /> Discard</Button>}
        </div>
        {dirty && (
          <p className="text-xs text-muted" data-testid="pending">
            Applies now: {pending.live.join(", ") || "—"} · after the AGV restarts: {pending.restart.join(", ") || "—"}
          </p>
        )}
        {errors.length > 0 && <p className="text-xs text-st-fault">{errors.join("; ")}</p>}
        <section aria-label="versions">
          <h3 className="mb-1 flex items-center gap-1 text-xs font-semibold uppercase text-muted"><History className="h-3 w-3" aria-hidden /> Versions</h3>
          <ul className="space-y-1">
            {[...(versions.data ?? [])].reverse().map((v) => (
              <li key={v.version} className="flex items-center gap-2 text-xs">
                <span className="font-medium">{versionLabel(v)}</span>
                <span className="text-muted">{v.created_by} · {new Date(v.created_at * 1000).toLocaleString()} · {v.changed.length ? v.changed.join(", ") : "no change"}</span>
                {v.version !== version && (
                  <Button size="sm" variant="ghost" className="ml-auto" onClick={() => void rollback(v.version)} disabled={!canEdit || busy} aria-label={`roll back to v${v.version}`}>
                    <RotateCcw className="h-3 w-3" aria-hidden /> Roll back
                  </Button>
                )}
              </li>
            ))}
            {!versions.data?.length && <li className="text-xs text-muted">No saved versions: the AGV uses the catalog defaults.</li>}
          </ul>
        </section>
      </CardContent>
    </Card>
  );
}

// ------------------------------------------------------------------ plots

function LinePlot({ series }: { series: Record<string, [number, number][]> }) {
  const entries = Object.entries(series).filter(([, s]) => s.length > 1);
  if (!entries.length) return null;
  const w = 640;
  const h = 240;
  const b = bounds(entries.map(([, s]) => s));
  return (
    <figure aria-label="live plot">
      <svg viewBox={`0 0 ${w} ${h}`} className="h-64 w-full rounded-xl border border-border bg-panel-2/60">
        {[0.25, 0.5, 0.75].map((f) => (
          <line key={f} x1={0} x2={w} y1={h * f} y2={h * f} stroke="var(--fcs-border)" strokeWidth={1} />
        ))}
        {entries.map(([name, s], i) => (
          <polyline key={name} points={polyline(s, b, w, h)} fill="none" stroke={COLORS[i % COLORS.length]} strokeWidth={2.2} strokeLinejoin="round" style={{ filter: `drop-shadow(0 0 4px ${COLORS[i % COLORS.length]})` }} />
        ))}
      </svg>
      <figcaption className="mt-1 flex flex-wrap gap-3 text-xs text-muted">
        {entries.map(([name], i) => (
          <span key={name}><span style={{ color: COLORS[i % COLORS.length] }}>━</span> {name}</span>
        ))}
        <span>t {b.x0.toFixed(1)}–{b.x1.toFixed(1)} s · y {b.y0.toFixed(3)}–{b.y1.toFixed(3)}</span>
      </figcaption>
    </figure>
  );
}

function WallPlot({ points, line }: { points: [number, number][]; line: [number, number][] }) {
  if (!points.length) return null;
  const n = 240;
  const b = squareBounds([...points, ...line]);
  const px = (x: number) => ((x - b.x0) / (b.x1 - b.x0)) * n;
  const py = (y: number) => n - ((y - b.y0) / (b.y1 - b.y0)) * n;
  const [a, b2] = line;
  // plot with +x up (ahead) and +y left, like looking down on the AGV
  return (
    <svg viewBox={`0 0 ${n} ${n}`} className="h-64 w-64 rounded-xl border border-border bg-panel-2/60" aria-label="wall points">
      {points.map(([x, y], i) => <circle key={i} cx={n - py(y)} cy={n - px(x)} r={1.5} fill={COLORS[0]} />)}
      {a && b2 && (
        <line x1={n - py(a[1])} y1={n - px(a[0])} x2={n - py(b2[1])} y2={n - px(b2[0])} stroke={COLORS[1]} strokeWidth={2} />
      )}
    </svg>
  );
}

// ------------------------------------------------------------------ wizards

/** Which part of the AGV each wizard calibrates (3D illustration). */
const PROCEDURE_PART: Record<string, Hotspot> = {
  imu_bias: "imu",
  odometry_linear: "wheel",
  odometry_angular: "wheel",
  lidar_offset: "lidar",
  steering_zero: "steering",
  motor_step: "wheel",
  camera_intrinsics: "camera",
};

const WIZARD_STEPS = ["Take control", "Choose", "Run", "Measure", "Result"];

function WizardSteps({ phase, failed }: { phase: number; failed: boolean }) {
  return (
    <ol className="flex items-center gap-1" aria-label="Wizard progress">
      {WIZARD_STEPS.map((label, i) => {
        const done = i < phase;
        const current = i === phase;
        return (
          <li key={label} className="flex grow items-center gap-1" aria-current={current ? "step" : undefined}>
            <span
              className={cn(
                "flex h-7 w-7 shrink-0 items-center justify-center rounded-full border text-xs font-semibold transition-colors",
                done && "border-accent bg-accent text-accent-fg",
                current && !failed && "border-accent text-accent-strong shadow-[0_0_14px_-2px_var(--fcs-accent-glow)]",
                current && failed && "border-st-fault text-st-fault",
                !done && !current && "border-border-strong text-muted",
              )}
            >
              {done ? <Check className="h-3.5 w-3.5" aria-hidden /> : i + 1}
            </span>
            <span className={cn("hidden whitespace-nowrap text-xs xl:inline", current ? "text-fg" : "text-muted")}>{label}</span>
            {i < WIZARD_STEPS.length - 1 && <span className={cn("mx-1 h-0.5 grow rounded-full", done ? "bg-accent" : "bg-border-strong")} aria-hidden />}
          </li>
        );
      })}
    </ol>
  );
}

function InputsForm({ specs, values, setValues }: {
  specs: InputSpec[];
  values: Record<string, string>;
  setValues: (v: Record<string, string>) => void;
}) {
  if (!specs.length) return null;
  return (
    <div className="grid grid-cols-[auto_1fr] items-center gap-x-2 gap-y-1">
      {specs.map((s) => (
        <label key={s.name} className="contents">
          <span className="text-xs">{s.label}{s.unit ? ` (${s.unit})` : ""}</span>
          <input
            className={cn(INPUT, "w-32")}
            type="number"
            step="any"
            placeholder={s.default != null ? String(s.default) : "—"}
            value={values[s.name] ?? ""}
            onChange={(e) => setValues({ ...values, [s.name]: e.target.value })}
            aria-label={s.name}
          />
        </label>
      ))}
    </div>
  );
}

function WizardCard({ agvId, canEdit, onProposal }: {
  agvId: number;
  canEdit: boolean;
  onProposal: (p: Record<string, number>) => void;
}) {
  const [session, setSession] = useState<string | null>(null);
  const [procedure, setProcedure] = useState(PROCEDURES[0]?.id ?? "imu_bias");
  const [status, setStatus] = useState<CalibrationStatus | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const gl = useMemo(() => webglAvailable(), []);
  const state = useTelemetry((s) => s.agvs[agvId]?.status?.state);
  const sessionRef = useRef(session);
  useEffect(() => {
    sessionRef.current = session;
  }, [session]);
  const controlLost = !!session && !!state && state !== "MANUAL";

  const call = async (action: string, extra: Record<string, unknown> = {}): Promise<CommandReply | null> => {
    if (!session) return null;
    return api<CommandReply>(`/agvs/${agvId}/calibration`, { method: "POST", body: { action, session_id: session, ...extra } });
  };

  useEffect(() => {
    if (!session) return;
    let alive = true;
    const t = setInterval(() => {
      void call("status")
        .then((r) => {
          if (alive && r) setStatus((r.data as { calibration: CalibrationStatus | null }).calibration);
        })
        .catch(() => undefined);
    }, POLL_MS);
    return () => {
      alive = false;
      clearInterval(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session, agvId]);

  useEffect(() => () => {
    if (sessionRef.current) void releaseControl(agvId).catch(() => undefined);
  }, [agvId]);

  useEffect(() => {
    if (controlLost) toast.error(`AGV left manual control (${state}): wizard stopped`);
  }, [controlLost, state]);

  const act = async (action: string, extra: Record<string, unknown> = {}) => {
    setBusy(true);
    try {
      const r = await call(action, extra);
      if (r) {
        const cal = (r.data as { calibration?: CalibrationStatus | null }).calibration;
        if (cal !== undefined) setStatus(cal);
        if (!r.ok) toast.error(r.message ?? "rejected");
        else setValues({});
      }
    } catch (err) {
      toast.error(`calibration: ${errorText(err)}`);
    } finally {
      setBusy(false);
    }
  };

  async function take() {
    try {
      const out = await acquireControl(agvId);
      setSession(out.session_id);
      setStatus(null);
    } catch (err) {
      toast.error(`control: ${errorText(err)}`);
    }
  }

  async function release() {
    try {
      await releaseControl(agvId);
    } finally {
      setSession(null);
      setStatus(null);
    }
  }

  const expects = status?.expects ?? [];
  const errs = inputErrors(expects, values);
  const running = status && ["ready", "running", "input"].includes(status.phase);

  return (
    <Card className="flex min-h-0 flex-col" data-testid="wizard-card">
      <CardHeader>
        <CardTitle>Calibration wizards</CardTitle>
        {session ? (
          <Button size="sm" variant="ghost" onClick={() => void release()}><LockOpen className="h-4 w-4" aria-hidden /> Release control</Button>
        ) : (
          <Button size="sm" variant="primary" onClick={() => void take()} disabled={!canEdit}><Lock className="h-4 w-4" aria-hidden /> Take control</Button>
        )}
      </CardHeader>
      <CardContent className="min-h-0 space-y-3 overflow-y-auto text-sm">
        <WizardSteps phase={!session ? 0 : !status || status.phase === "cancelled" ? 1 : status.phase === "running" || status.phase === "ready" ? 2 : status.phase === "input" ? 3 : status.phase === "done" ? 4 : 2} failed={status?.phase === "failed"} />
        <div className="relative h-52 overflow-hidden rounded-xl border border-border bg-panel-2/40">
          {gl ? (
            <Suspense fallback={<Skeleton className="h-full rounded-none" />}>
              <AgvViewer agvId={agvId} hotspot={PROCEDURE_PART[procedure] ?? null} className="h-full" label="Part being calibrated" autoRotate={false} />
            </Suspense>
          ) : null}
          <div className="absolute left-3 top-3 rounded-lg border border-border bg-panel-3/85 px-2.5 py-1 text-xs backdrop-blur">
            Calibrating: <strong>{PROCEDURE_PART[procedure] ? HOTSPOT_LABEL[PROCEDURE_PART[procedure]] : "–"}</strong> · {PROCEDURES.find((p) => p.id === procedure)?.hint}
          </div>
        </div>
        {status?.phase === "done" && (
          <motion.div
            className="flex items-center gap-3 rounded-xl border border-st-running/50 bg-st-running/10 p-3 text-st-running"
            initial={{ opacity: 0, scale: 0.96 }}
            animate={{ opacity: 1, scale: 1 }}
            transition={{ type: "spring", stiffness: 320, damping: 24 }}
            role="status"
          >
            <CircleCheck className="h-8 w-8 shrink-0" aria-hidden />
            <div>
              <div className="font-semibold">Calibration complete</div>
              <div className="text-xs text-muted">Review the proposed values, copy them into the draft, then save a parameter version (rollback stays available).</div>
            </div>
          </motion.div>
        )}
        {!canEdit && <p className="text-muted">Calibration needs the engineer role.</p>}
        {canEdit && !session && (
          <p className="text-muted">
            Wizards run in manual control: take control first (enable motion for the wizards that move). The AGV stops when this
            screen stops polling, on any E-stop or fault, and when control is released.
          </p>
        )}
        <div className="flex flex-wrap gap-1" role="radiogroup" aria-label="procedure">
          {PROCEDURES.map((p) => (
            <Button key={p.id} size="sm" variant={procedure === p.id ? "primary" : "default"} onClick={() => setProcedure(p.id)} disabled={!!running} title={p.hint} aria-pressed={procedure === p.id}>
              {p.title}
            </Button>
          ))}
        </div>
        {controlLost && <p className="text-st-fault">The AGV left manual control: release and take control again.</p>}
        {session && !running && !controlLost && (
          <Button variant="primary" onClick={() => void act("start", { procedure })} disabled={busy}>
            <Play className="h-4 w-4" aria-hidden /> Start {PROCEDURES.find((p) => p.id === procedure)?.title}
          </Button>
        )}
        {status && (
          <div className="space-y-2" data-testid="wizard-status">
            <p>
              <span className="mr-2 rounded bg-panel-2 px-2 py-0.5 text-xs uppercase">{status.phase}</span>
              {status.message}
              {status.moves && status.phase === "running" && <span className="ml-2 text-st-warning">AGV moving</span>}
            </p>
            <InputsForm specs={expects} values={values} setValues={setValues} />
            {errs.length > 0 && <p className="text-xs text-st-fault">{errs.join("; ")}</p>}
            <div className="flex flex-wrap gap-2">
              {status.phase === "ready" && (
                <Button variant="primary" disabled={busy || errs.length > 0} onClick={() => void (async () => {
                  if (Object.keys(values).length) await act("start", { procedure: status.procedure, inputs: parseInputs(expects, values) });
                  await act("next");
                })()}>
                  <SkipForward className="h-4 w-4" aria-hidden /> Next
                </Button>
              )}
              {status.phase === "input" && (
                <>
                  <Button variant="primary" disabled={busy || errs.length > 0} onClick={() => void act("input", { inputs: parseInputs(expects, values) })}>
                    <Check className="h-4 w-4" aria-hidden /> {status.procedure === "camera_intrinsics" ? "Solve" : "Submit"}
                  </Button>
                  {status.procedure === "camera_intrinsics" && (
                    <Button disabled={busy} onClick={() => void act("next")}><SkipForward className="h-4 w-4" aria-hidden /> Capture more</Button>
                  )}
                </>
              )}
              {running && <Button variant="danger" disabled={busy} onClick={() => void act("cancel")}><Square className="h-4 w-4" aria-hidden /> Cancel</Button>}
            </div>
            <LinePlot series={status.series} />
            <WallPlot points={status.points} line={status.line} />
            {Object.keys(status.result).length > 0 && (
              <table className="text-xs" aria-label="result">
                <tbody>
                  {Object.entries(status.result).map(([k, v]) => (
                    <tr key={k}><td className="pr-3 text-muted">{k}</td><td>{formatValue(v, "")}</td></tr>
                  ))}
                </tbody>
              </table>
            )}
            {status.phase === "done" && Object.keys(status.proposal).length > 0 && (
              <div className="rounded-md border border-st-running/50 p-2" data-testid="proposal">
                <p className="mb-1 text-xs font-semibold">Proposed values</p>
                <ul className="text-xs">
                  {Object.entries(status.proposal).map(([k, v]) => <li key={k}>{k} = {formatValue(v, "")}</li>)}
                </ul>
                <Button size="sm" variant="success" className="mt-2" onClick={() => onProposal(status.proposal)}>
                  <Check className="h-4 w-4" aria-hidden /> Use in the parameter draft
                </Button>
              </div>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export function Tuning() {
  const selected = useUi((s) => s.selected);
  const canEdit = useCan("tuning");
  const catalog = useQuery({ queryKey: ["params-catalog"], queryFn: () => api<ParamSpec[]>("/params/catalog") });
  const [drafts, setDrafts] = useState<Record<number, Record<string, number>>>({});
  const draft = selected != null ? drafts[selected] ?? {} : {};
  const setDraft = (d: Record<string, number>) => selected != null && setDrafts({ ...drafts, [selected]: d });
  return (
    <div className="grid h-full min-h-0 grid-cols-[16rem_minmax(0,1fr)_minmax(0,1.1fr)] gap-3 p-3">
      <AgvPicker />
      {selected == null ? (
        <p className="col-span-2 p-3 text-sm text-muted">Select an AGV on the left.</p>
      ) : (
        <>
          <ParamsCard key={`p${selected}`} agvId={selected} canEdit={canEdit} draft={draft} setDraft={setDraft} />
          <WizardCard key={`w${selected}`} agvId={selected} canEdit={canEdit} onProposal={(p) => {
            setDraft(mergeProposal(catalog.data ?? [], draft, p));
            toast.ok("proposal copied into the draft: review and save");
          }} />
        </>
      )}
    </div>
  );
}
