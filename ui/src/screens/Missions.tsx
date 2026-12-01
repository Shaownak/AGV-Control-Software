// Missions (MASTER_PROMPT §8 screen 5): build mission programs, validate them against their route graph, save
// versions, publish to AGVs, start / pause / resume / cancel them, set signals, and follow progress live.
// Editing and publishing need an engineer; running missions needs an operator (docs/backend_api.md §1).
import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { Anchor, ArrowDown, ArrowUp, BatteryCharging, CheckCircle2, GripVertical, ListChecks, MapPin, Pause, Play, Plus, Radio, Repeat, Save, Send, Square, Timer, Trash2, XCircle, type LucideIcon } from "lucide-react";
import { useMemo, useState } from "react";

import { ApiError, api } from "../api/client";
import { useCan } from "../api/permissions";
import { mapKeys, useRouteGraphs } from "../api/queries";
import { isStale, useTelemetry } from "../api/telemetry";
import type { DocInfo, PublishOut } from "../api/types";
import { StatusBadge } from "../components/StatusBadge";
import { Button } from "../components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card";
import { EmptyState, errorText, queryState } from "../components/ui/state";
import type { components } from "../generated/api";
import type { MissionProgram, MissionRule, MissionStep, RouteGraph, StepType } from "../generated/fleet_api";
import { runCommand, useNow } from "../hooks";
import { cn } from "../lib/utils";
import { statusLook } from "../status";
import { toast } from "../store";
import { summarizePublish } from "./mapStudioLogic";
import {
  chargeRule,
  ID_PATTERN,
  localErrors,
  moveStep,
  newMission,
  newStep,
  progressText,
  reorderStep,
  STEP_TYPES,
  targetNodes,
  toDoc,
} from "./missionsLogic";

type ValidationOut = components["schemas"]["ValidationOut"];
type DocSaved = components["schemas"]["DocSaved"];
type ConfigItem = components["schemas"]["ConfigItem"];

const field = "h-9 w-full rounded-md border px-2 text-sm";

/** One icon and colour per step type (the timeline nodes). */
const STEP_ICON: Record<StepType, { icon: LucideIcon; color: string }> = {
  go_to: { icon: MapPin, color: "#22d3ee" },
  wait_s: { icon: Timer, color: "#94a3b8" },
  wait_for_signal: { icon: Radio, color: "#e879f9" },
  dock: { icon: Anchor, color: "#a78bfa" },
  charge_until_pct: { icon: BatteryCharging, color: "#f59e0b" },
  loop: { icon: Repeat, color: "#2dd4bf" },
};

function StepIcon({ type }: { type: StepType }) {
  const { icon: I, color } = STEP_ICON[type];
  return <I className="h-4 w-4" style={{ color }} aria-hidden />;
}
const missionKeys = { list: ["missions"] as const, doc: (id: string) => ["missions", id] as const };

function useMissions() {
  return useQuery({ queryKey: missionKeys.list, queryFn: ({ signal }) => api<DocInfo[]>("/missions", { signal }) });
}

function useGraph(id: string) {
  return useQuery({
    queryKey: mapKeys.routeGraph(id),
    queryFn: ({ signal }) => api<RouteGraph>(`/route-graphs/${encodeURIComponent(id)}`, { signal }),
    enabled: !!id,
  });
}

// ------------------------------------------------------------------ list

function MissionList({ selected, onSelect, onNew }: { selected: string | null; onSelect: (id: string) => void; onNew: (id: string) => void }) {
  const missions = useMissions();
  const canEdit = useCan("edit_maps");
  const [newId, setNewId] = useState("");
  const list = missions.data ?? [];
  const idOk = ID_PATTERN.test(newId) && !list.some((m) => m.doc_id === newId);
  return (
    <Card className="flex min-h-0 flex-col">
      <CardHeader>
        <CardTitle>Missions</CardTitle>
      </CardHeader>
      <CardContent className="min-h-0 space-y-1 overflow-y-auto text-sm">
        {queryState(missions, {
          what: "the missions",
          isEmpty: (d) => d.length === 0,
          empty: <EmptyState icon={ListChecks} title="No missions yet." hint="Create one below: a list of steps the AGV runs on its own." />,
        })}
        {list.map((m) => (
          <button
            key={m.doc_id}
            type="button"
            onClick={() => onSelect(m.doc_id)}
            aria-pressed={m.doc_id === selected}
            className={cn("w-full rounded-md border p-2 text-left", m.doc_id === selected ? "border-fg/40 bg-panel-2" : "border-border hover:border-muted")}
          >
            <div className="font-medium">{m.doc_id}</div>
            <div className="text-xs text-muted">
              v{m.version} · graph {m.ref_id || "–"} · {m.created_by}
            </div>
          </button>
        ))}
        {canEdit && (
          <form
            className="flex gap-1 pt-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (idOk) {
                onNew(newId);
                setNewId("");
              }
            }}
          >
            <input className={field} placeholder="new mission id" aria-label="New mission id" value={newId} onChange={(e) => setNewId(e.target.value)} />
            <Button size="sm" type="submit" disabled={!idOk} aria-label="Create mission">
              <Plus className="h-4 w-4" aria-hidden />
            </Button>
          </form>
        )}
      </CardContent>
    </Card>
  );
}

// ------------------------------------------------------------------ editor

function StepRow({ step, index, count, graph, canEdit, onChange, onMove, onRemove, onDropAt, liveHere }: {
  step: MissionStep;
  index: number;
  count: number;
  graph: RouteGraph | undefined;
  canEdit: boolean;
  onChange: (s: MissionStep) => void;
  onMove: (delta: -1 | 1) => void;
  onRemove: () => void;
  /** Drag and drop: a step dragged from `from` was dropped on this one. */
  onDropAt: (from: number) => void;
  /** AGVs running this mission that are on this step right now. */
  liveHere: string[];
}) {
  const n = index + 1;
  const nodes = targetNodes(graph, step.type);
  const [over, setOver] = useState(false);
  const [grab, setGrab] = useState(false);
  const look = STEP_ICON[step.type];
  const Icon = look.icon;
  const live = liveHere.length > 0;
  return (
    <li
      className={cn("relative pl-12", over && "before:absolute before:-top-2 before:left-12 before:right-0 before:h-0.5 before:rounded-full before:bg-accent")}
      data-testid="mission-step"
      draggable={canEdit && grab}
      onDragStart={(e) => {
        e.dataTransfer.setData("text/x-fcs-step", String(index));
        e.dataTransfer.effectAllowed = "move";
      }}
      onDragEnd={() => setGrab(false)}
      onDragOver={(e) => {
        if (!canEdit) return;
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        const from = Number(e.dataTransfer.getData("text/x-fcs-step"));
        if (Number.isInteger(from)) onDropAt(from);
      }}
    >
      {index < count - 1 && <span className="absolute bottom-[-0.75rem] left-[1.4rem] top-11 w-px bg-border-strong" aria-hidden />}
      <span
        className={cn("absolute left-2 top-2.5 flex h-8 w-8 items-center justify-center rounded-full border-2 bg-panel-3", live && "animate-pulse")}
        style={{ borderColor: look.color, color: look.color, boxShadow: live ? `0 0 16px ${look.color}` : undefined }}
        aria-hidden
      >
        <Icon className="h-4 w-4" />
      </span>
      <div className={cn("space-y-1.5 rounded-xl border border-border bg-panel-2/50 p-2.5 transition-colors", live && "border-fg/35 bg-panel-3")}>
      <div className="flex items-center gap-1">
        {canEdit && (
          <span
            className="flex h-9 w-6 cursor-grab items-center justify-center text-subtle hover:text-fg active:cursor-grabbing"
            onPointerDown={() => setGrab(true)}
            onPointerUp={() => setGrab(false)}
            title="Drag to reorder"
            aria-hidden
          >
            <GripVertical className="h-4 w-4" />
          </span>
        )}
        <span className="w-6 text-right font-mono text-xs text-muted">{n}</span>
        <select className={field} aria-label={`Step ${n} type`} value={step.type} disabled={!canEdit} onChange={(e) => onChange(newStep(e.target.value as StepType))}>
          {STEP_TYPES.map((t) => (
            <option key={t.type} value={t.type}>
              {t.label}
            </option>
          ))}
        </select>
        <Button size="icon" variant="ghost" aria-label={`Move step ${n} up`} disabled={!canEdit || index === 0} onClick={() => onMove(-1)}>
          <ArrowUp className="h-4 w-4" />
        </Button>
        <Button size="icon" variant="ghost" aria-label={`Move step ${n} down`} disabled={!canEdit || index === count - 1} onClick={() => onMove(1)}>
          <ArrowDown className="h-4 w-4" />
        </Button>
        <Button size="icon" variant="ghost" aria-label={`Remove step ${n}`} disabled={!canEdit || count === 1} onClick={onRemove}>
          <Trash2 className="h-4 w-4" />
        </Button>
      </div>
      <div className="grid grid-cols-2 gap-1.5 pl-7 text-xs text-muted">
        {(step.type === "go_to" || step.type === "dock") && (
          <label className="col-span-2 space-y-0.5">
            Node
            <select className={field} value={step.target ?? ""} disabled={!canEdit} onChange={(e) => onChange({ ...step, target: e.target.value })}>
              <option value="">– pick a node –</option>
              {nodes.map((nd) => (
                <option key={nd.id} value={nd.id}>
                  {nd.id} ({nd.type})
                </option>
              ))}
            </select>
          </label>
        )}
        {step.type === "go_to" && (
          <label className="col-span-2 space-y-0.5">
            Payload after arriving
            <select
              className={field}
              value={step.loaded_after == null ? "" : step.loaded_after ? "loaded" : "empty"}
              disabled={!canEdit}
              onChange={(e) => onChange({ ...step, loaded_after: e.target.value === "" ? null : e.target.value === "loaded" })}
            >
              <option value="">unchanged</option>
              <option value="loaded">loaded</option>
              <option value="empty">empty</option>
            </select>
          </label>
        )}
        {step.type === "wait_for_signal" && (
          <>
            <label className="space-y-0.5">
              Signal name
              <input className={field} value={step.target ?? ""} disabled={!canEdit} onChange={(e) => onChange({ ...step, target: e.target.value })} />
            </label>
            <label className="space-y-0.5">
              Alarm after s (0 = never)
              <input className={field} type="number" min={0} value={step.timeout_s ?? 0} disabled={!canEdit} onChange={(e) => onChange({ ...step, timeout_s: Number(e.target.value) })} />
            </label>
          </>
        )}
        {(step.type === "wait_s" || step.type === "charge_until_pct" || step.type === "loop") && (
          <label className="space-y-0.5">
            {step.type === "wait_s" ? "Seconds" : step.type === "charge_until_pct" ? "Battery %" : "Times (0 = forever)"}
            <input className={field} type="number" min={0} value={step.value ?? 0} disabled={!canEdit} onChange={(e) => onChange({ ...step, value: Number(e.target.value) })} />
          </label>
        )}
        <p className="col-span-2">{STEP_TYPES.find((t) => t.type === step.type)?.help}</p>
      </div>
      {live && (
        <div className="flex flex-wrap gap-1 pl-7">
          {liveHere.map((name) => (
            <span key={name} className="rounded-md border border-border-strong bg-panel-3 px-2 py-0.5 text-xs font-medium text-fg">
              {name} here
            </span>
          ))}
        </div>
      )}
      </div>
    </li>
  );
}

function RuleRow({ rule, graph, canEdit, onChange, onRemove }: { rule: MissionRule; graph: RouteGraph | undefined; canEdit: boolean; onChange: (r: MissionRule) => void; onRemove: () => void }) {
  return (
    <li className="grid grid-cols-[1fr_1fr_1fr_auto] items-end gap-1 rounded-md border border-border p-2 text-xs text-muted" data-testid="mission-rule">
      <label className="space-y-0.5">
        Charge below %
        <input className={field} type="number" min={1} max={99} value={rule.value} disabled={!canEdit} onChange={(e) => onChange({ ...rule, value: Number(e.target.value) })} />
      </label>
      <label className="space-y-0.5">
        Resume above %
        <input className={field} type="number" min={2} max={100} value={rule.resume_above_pct ?? 80} disabled={!canEdit} onChange={(e) => onChange({ ...rule, resume_above_pct: Number(e.target.value) })} />
      </label>
      <label className="space-y-0.5">
        Charger
        <select className={field} value={rule.target ?? ""} disabled={!canEdit} onChange={(e) => onChange({ ...rule, target: e.target.value })}>
          <option value="">nearest free</option>
          {targetNodes(graph, "dock").map((nd) => (
            <option key={nd.id} value={nd.id}>
              {nd.id}
            </option>
          ))}
        </select>
      </label>
      <Button size="icon" variant="ghost" aria-label="Remove charging rule" disabled={!canEdit} onClick={onRemove}>
        <Trash2 className="h-4 w-4" />
      </Button>
    </li>
  );
}

function Editor({ draft, update, baseVersion, onSaved }: {
  draft: MissionProgram;
  /** Functional update: several quick edits (e.g. adding steps) each build on the previous one. */
  update: (fn: (m: MissionProgram) => MissionProgram) => void;
  baseVersion: number;
  onSaved: (out: DocSaved) => void;
}) {
  const canEdit = useCan("edit_maps");
  const graphs = useRouteGraphs();
  const graph = useGraph(draft.route_graph_id ?? "");
  // A validation result belongs to the draft it checked; any edit makes it disappear.
  const [checked, setChecked] = useState<{ draft: MissionProgram; out: ValidationOut } | null>(null);
  const server = checked?.draft === draft ? checked.out : null;
  const setServer = (out: ValidationOut) => setChecked({ draft, out });
  const [busy, setBusy] = useState(false);
  const local = localErrors(draft);
  const steps = draft.steps;
  const editSteps = (fn: (s: MissionStep[]) => MissionStep[]) => update((m) => ({ ...m, steps: fn(m.steps) }));
  const editRules = (fn: (r: MissionRule[]) => MissionRule[]) => update((m) => ({ ...m, rules: fn(m.rules ?? []) }));
  const rules = draft.rules ?? [];
  // Live progress on the timeline: AGVs running this mission and the step each is on (a string key re-renders only
  // when a step changes, not with every status).
  const liveKey = useTelemetry((s) =>
    Object.values(s.agvs)
      .filter((a) => a.online && a.status?.mission?.mission_id === draft.mission_id && a.status.mission.state !== "none")
      .map((a) => `${a.name}:${a.status?.mission?.step ?? 0}`)
      .join("|"),
  );
  const live = liveKey
    ? liveKey.split("|").map((k) => {
        const i = k.lastIndexOf(":");
        return { name: k.slice(0, i), step: Number(k.slice(i + 1)) };
      })
    : [];


  const validate = async () => {
    try {
      setServer(await api<ValidationOut>("/missions/validate", { method: "POST", body: { doc: toDoc(draft) } }));
    } catch (err) {
      toast.error(`Validate: ${errorText(err)}`);
    }
  };
  const save = async () => {
    setBusy(true);
    try {
      const out = await api<DocSaved>(`/missions/${encodeURIComponent(draft.mission_id)}`, {
        method: "PUT",
        body: { doc: toDoc(draft), base_version: baseVersion || null },
      });
      setServer(out.validation);
      onSaved(out);
      toast.ok(`Mission ${out.doc_id} saved as v${out.version}${out.validation.ok ? "" : " (not valid yet: it cannot be published)"}`);
    } catch (err) {
      toast.error(`Save: ${errorText(err)}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card className="flex min-h-0 flex-col" data-testid="mission-editor">
      <CardHeader>
        <CardTitle>Program {draft.mission_id}</CardTitle>
        <span className="text-xs text-muted">{baseVersion ? `editing v${baseVersion}` : "new, not saved"}</span>
      </CardHeader>
      <CardContent className="min-h-0 space-y-3 overflow-y-auto text-sm">
        <div className="grid grid-cols-2 gap-2">
          <label className="space-y-0.5 text-xs text-muted">
            Name
            <input className={field} value={draft.name ?? ""} disabled={!canEdit} onChange={(e) => {
              const name = e.target.value;
              update((m) => ({ ...m, name }));
            }} />
          </label>
          <label className="space-y-0.5 text-xs text-muted">
            Route graph
            <select className={field} value={draft.route_graph_id ?? ""} disabled={!canEdit} onChange={(e) => {
              const id = e.target.value;
              update((m) => ({ ...m, route_graph_id: id }));
            }}>
              <option value="">– pick –</option>
              {(graphs.data ?? []).map((g) => (
                <option key={g.doc_id} value={g.doc_id}>
                  {g.doc_id} (v{g.version})
                </option>
              ))}
            </select>
          </label>
        </div>
        <section aria-label="Steps">
          <h3 className="mb-1 text-xs font-semibold uppercase text-muted">Steps</h3>
          <ol className="space-y-3">
            {steps.map((s, i) => (
              <StepRow
                onDropAt={(from) => editSteps((ss) => reorderStep(ss, from, i))}
                liveHere={live.filter((a) => a.step === i).map((a) => a.name)}
                key={i}
                step={s}
                index={i}
                count={steps.length}
                graph={graph.data}
                canEdit={canEdit}
                onChange={(next) => editSteps((ss) => ss.map((x, j) => (j === i ? next : x)))}
                onMove={(d) => editSteps((ss) => moveStep(ss, i, d))}
                onRemove={() => editSteps((ss) => ss.filter((_, j) => j !== i))}
              />
            ))}
          </ol>
          {canEdit && (
            <div className="mt-3 flex flex-wrap gap-1.5 pl-12">
              {STEP_TYPES.map((t) => (
                <Button key={t.type} size="sm" onClick={() => editSteps((ss) => [...ss, newStep(t.type)])} aria-label={`Add step: ${t.label}`}>
                  <Plus className="h-3 w-3" aria-hidden />
                  <StepIcon type={t.type} />
                  {t.label}
                </Button>
              ))}
            </div>
          )}
        </section>
        <section aria-label="Rules">
          <h3 className="mb-1 text-xs font-semibold uppercase text-muted">Rules</h3>
          <ul className="space-y-1">
            {rules.map((r, i) => (
              <RuleRow
                key={i}
                rule={r}
                graph={graph.data}
                canEdit={canEdit}
                onChange={(next) => editRules((rs) => rs.map((x, j) => (j === i ? next : x)))}
                onRemove={() => editRules((rs) => rs.filter((_, j) => j !== i))}
              />
            ))}
          </ul>
          {rules.length === 0 && <p className="text-xs text-muted">No rules: the AGV's own battery policy applies when it is idle.</p>}
          {canEdit && rules.length === 0 && (
            <Button size="sm" variant="ghost" className="mt-1" onClick={() => editRules(() => [chargeRule()])}>
              <Plus className="h-3 w-3" aria-hidden /> Charge when low
            </Button>
          )}
        </section>
        <section aria-label="Checks" className="space-y-1">
          {local.map((e) => (
            <p key={e} className="flex items-start gap-1 text-xs text-st-warning">
              <XCircle className="mt-0.5 h-3 w-3 shrink-0" aria-hidden /> {e}
            </p>
          ))}
          {server && (server.ok ? (
            <p className="flex items-center gap-1 text-xs text-st-running">
              <CheckCircle2 className="h-3 w-3" aria-hidden /> Valid against route graph {draft.route_graph_id}.
            </p>
          ) : null)}
          {server?.errors.map((e) => (
            <p key={e} className="flex items-start gap-1 text-xs text-st-fault">
              <XCircle className="mt-0.5 h-3 w-3 shrink-0" aria-hidden /> {e}
            </p>
          ))}
          {server?.warnings.map((w) => (
            <p key={w} className="text-xs text-st-warning">{w}</p>
          ))}
        </section>
        <div className="flex gap-2">
          <Button size="sm" disabled={local.length > 0} onClick={() => void validate()}>
            <CheckCircle2 className="h-4 w-4" aria-hidden /> Validate
          </Button>
          <Button size="sm" variant="primary" disabled={!canEdit || busy || local.length > 0} onClick={() => void save()} title={canEdit ? "" : "Editing missions needs an engineer"}>
            <Save className="h-4 w-4" aria-hidden /> {busy ? "Saving…" : "Save version"}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

// ------------------------------------------------------------------ run

function RunPanel({ missionId, version }: { missionId: string | null; version: number }) {
  const agvs = useTelemetry((s) => s.agvs);
  const config = useTelemetry((s) => s.config);
  const now = useNow(1000);
  const canRun = useCan("missions_run");
  const canPublish = useCan("publish_config");
  const qc = useQueryClient();
  const [chosen, setChosen] = useState<Set<number>>(new Set());
  const [signal, setSignal] = useState("");
  const [publishing, setPublishing] = useState(false);
  const list = useMemo(() => Object.values(agvs).sort((a, b) => a.agv_id - b.agv_id), [agvs]);
  const ids = list.map((a) => a.agv_id).join(",");
  const stored = useQueries({
    queries: ids
      .split(",")
      .filter(Boolean)
      .map((id) => ({
        queryKey: ["agv-config", Number(id), "mission"],
        queryFn: ({ signal: s }: { signal: AbortSignal }) => api<ConfigItem[]>(`/agvs/${id}/config/mission`, { signal: s }),
        retry: false,
        staleTime: 10_000,
      })),
  });
  const storedOn = (agvId: number): number | null => {
    const i = list.findIndex((a) => a.agv_id === agvId);
    const items = stored[i]?.data;
    return items?.find((c) => c.doc_id === missionId)?.version ?? null;
  };

  const publish = async () => {
    if (!missionId) return;
    setPublishing(true);
    try {
      const out = await api<PublishOut>(`/missions/${encodeURIComponent(missionId)}/publish`, { method: "POST", body: { agv_ids: [...chosen] } });
      for (const r of summarizePublish(out, (id) => agvs[id]?.name ?? `AGV ${id}`)) (r.ok ? toast.ok : toast.error)(r.text);
      void qc.invalidateQueries({ queryKey: ["agv-config"] });
    } catch (err) {
      toast.error(`Publish: ${err instanceof ApiError ? err.detail : String(err)}`);
    } finally {
      setPublishing(false);
    }
  };

  return (
    <Card className="flex min-h-0 flex-col" data-testid="mission-run">
      <CardHeader>
        <CardTitle>Run</CardTitle>
      </CardHeader>
      <CardContent className="min-h-0 space-y-2 overflow-y-auto text-sm">
        {list.length === 0 && <EmptyState title="No AGVs seen yet." />}
        <ul className="space-y-2">
          {list.map((a) => {
            const stale = isStale(a, config, now);
            const st = a.status;
            const prog = st?.mission;
            const onAgv = storedOn(a.agv_id);
            const running = st?.state === "RUNNING_MISSION" || st?.state === "CHARGING";
            const disabled = !canRun || !a.online || stale;
            return (
              <li key={a.agv_id} className="space-y-1 rounded-md border border-border p-2" data-testid={`run-${a.agv_id}`}>
                <div className="flex items-center gap-2">
                  {missionId && canPublish && (
                    <input
                      type="checkbox"
                      aria-label={`Publish to ${a.name}`}
                      checked={chosen.has(a.agv_id)}
                      disabled={!a.online}
                      onChange={(e) => {
                        const next = new Set(chosen);
                        if (e.target.checked) next.add(a.agv_id);
                        else next.delete(a.agv_id);
                        setChosen(next);
                      }}
                    />
                  )}
                  <span className="font-medium">{a.name}</span>
                  <StatusBadge look={statusLook(st?.state, a.online, stale)} className="ml-auto" />
                </div>
                <div className="text-xs text-muted">{progressText(prog)}</div>
                {missionId && (
                  <div className="text-xs text-muted">
                    {missionId} on this AGV: {onAgv == null ? "not stored" : `v${onAgv}${onAgv < version ? " (older than the PC)" : ""}`}
                  </div>
                )}
                <div className="flex flex-wrap gap-1">
                  {missionId && (
                    <Button size="sm" variant="success" disabled={disabled || running || onAgv == null} onClick={() => void runCommand({ agvId: a.agv_id, command: "start_mission", params: { mission_id: missionId } }, `${a.name}: ${missionId} started`)}>
                      <Play className="h-4 w-4" aria-hidden /> Start {missionId}
                    </Button>
                  )}
                  {st?.state === "PAUSED" ? (
                    <Button size="sm" disabled={disabled} onClick={() => void runCommand({ agvId: a.agv_id, command: "resume" }, `${a.name}: resumed`)}>
                      <Play className="h-4 w-4" aria-hidden /> Resume
                    </Button>
                  ) : (
                    <Button size="sm" variant="warning" disabled={disabled || st?.state !== "RUNNING_MISSION"} onClick={() => void runCommand({ agvId: a.agv_id, command: "pause" }, `${a.name}: paused`)}>
                      <Pause className="h-4 w-4" aria-hidden /> Pause
                    </Button>
                  )}
                  <Button size="sm" disabled={disabled || !(running || st?.state === "PAUSED")} onClick={() => void runCommand({ agvId: a.agv_id, command: "cancel_mission" }, `${a.name}: mission cancelled`)}>
                    <Square className="h-4 w-4" aria-hidden /> Cancel
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>
        {missionId && canPublish && (
          <Button size="sm" variant="primary" disabled={publishing || chosen.size === 0 || !version} onClick={() => void publish()} title={version ? "" : "Save the mission first"}>
            <Send className="h-4 w-4" aria-hidden /> {publishing ? "Publishing…" : `Publish v${version || "?"} to ${chosen.size} AGV${chosen.size === 1 ? "" : "s"}`}
          </Button>
        )}
        <form
          className="space-y-1 border-t border-border pt-2"
          onSubmit={(e) => {
            e.preventDefault();
            const name = signal.trim();
            if (!name) return;
            for (const a of list.filter((x) => x.online)) void runCommand({ agvId: a.agv_id, command: "signal", params: { name } });
            toast.ok(`Signal "${name}" sent to the online AGVs`);
            setSignal("");
          }}
        >
          <label className="block space-y-0.5 text-xs text-muted">
            Signal (for "wait for signal" steps)
            <div className="flex gap-1">
              <input className={field} value={signal} onChange={(e) => setSignal(e.target.value)} placeholder="e.g. s1_loaded" />
              <Button size="sm" type="submit" disabled={!canRun || !signal.trim()} aria-label="Send signal">
                <Radio className="h-4 w-4" aria-hidden />
              </Button>
            </div>
          </label>
        </form>
      </CardContent>
    </Card>
  );
}

// ------------------------------------------------------------------ screen

export function Missions() {
  const [selected, setSelected] = useState<string | null>(null);
  const [edits, setDraft] = useState<MissionProgram | null>(null); // local changes (or a new mission) over the stored one
  const [savedVersion, setSavedVersion] = useState<number | null>(null);
  const graphs = useRouteGraphs();
  const qc = useQueryClient();
  const doc = useQuery({
    queryKey: missionKeys.doc(selected ?? ""),
    queryFn: ({ signal }) => api<MissionProgram>(`/missions/${encodeURIComponent(selected ?? "")}`, { signal }),
    enabled: !!selected,
    retry: false,
  });

  const loaded = doc.data?.mission_id === selected ? doc.data : undefined;
  const draft = edits ?? loaded ?? null;
  const baseVersion = savedVersion ?? (edits && !loaded ? 0 : (loaded?.version ?? 0));

  return (
    <div className="grid h-full min-h-0 grid-cols-[14rem_minmax(0,1fr)_19rem] gap-3 p-3 2xl:grid-cols-[16rem_minmax(0,1fr)_22rem]">
      <MissionList
        selected={selected}
        onSelect={(id) => {
          setSelected(id);
          setDraft(null);
          setSavedVersion(null);
        }}
        onNew={(id) => {
          setSelected(id);
          setSavedVersion(null);
          setDraft(newMission(id, graphs.data?.[0]?.doc_id ?? ""));
        }}
      />
      {draft ? (
        <Editor
          draft={draft}
          update={(fn) => setDraft((prev) => fn(prev ?? draft))}
          baseVersion={baseVersion}
          onSaved={(out) => {
            setSavedVersion(out.version);
            void qc.invalidateQueries({ queryKey: missionKeys.list });
            void qc.invalidateQueries({ queryKey: missionKeys.doc(out.doc_id) });
          }}
        />
      ) : (
        <Card className="flex items-center justify-center">
          {(selected &&
            queryState(doc, { what: `mission ${selected}`, loadingLabel: `Loading ${selected}…` })) ?? (
            <EmptyState
              icon={ListChecks}
              title="Pick or create a mission."
              hint="A mission is a list of steps (go to, wait, wait for a signal, dock, charge, loop) that an AGV runs on its own, also with the PC off."
            />
          )}
        </Card>
      )}
      {/* Only a saved mission can be published and started. */}
      <RunPanel missionId={draft && baseVersion > 0 ? draft.mission_id : null} version={baseVersion} />
    </div>
  );
}
