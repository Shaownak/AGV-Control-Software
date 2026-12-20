// Side panel of the Map Studio route editor: tools, properties of the selection, validation, save, publish, versions.
import { CircleAlert, CircleCheck, CircleDot, FilePlus2, History as HistoryIcon, Loader2, MousePointer2, Redo2, Save, Send, Spline, Trash2, TriangleAlert, Undo2, WandSparkles } from "lucide-react";
import { useState } from "react";

import { useCan } from "../api/permissions";
import { useAgvRoster } from "../api/telemetry";
import { Button } from "../components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card";
import type { RouteLane, RouteNode } from "../generated/fleet_api";
import { LIMITS } from "../lib/config";
import { cn } from "../lib/utils";
import {
  deleteLane,
  deleteNode,
  ID_RE,
  laneLength,
  groupWarnings,
  LANE_SPEED_MIN_M_S,
  LANE_WIDTH_MAX_M,
  LANE_WIDTH_MIN_M,
  reverseLane,
  updateLane,
  updateNode,
  type NodeType,
} from "../map/graphEdit";
import { clearanceFor } from "../map/suggestRoutes";
import { AGV_WIDTH_M } from "../map/transform";
import type { RouteEditor, Tool } from "../map/useRouteEditor";
import { toast } from "../store";
import { summarizePublish } from "./mapStudioLogic";

const NODE_TYPES: NodeType[] = ["waypoint", "station", "charger", "dock"];
const TOOLS: { tool: Tool; label: string; icon: typeof MousePointer2; hint: string }[] = [
  { tool: "select", label: "Select", icon: MousePointer2, hint: "Click to select, drag nodes to move them" },
  { tool: "node", label: "Node", icon: CircleDot, hint: "Click empty floor to add a node" },
  { tool: "lane", label: "Lane", icon: Spline, hint: "Click node, then node: a lane (keeps going from the last node; Esc stops)" },
];

const input = "h-9 w-full rounded-md border px-2 text-sm";

/** Floating tool palette over the map (design-tool style): tools, node type, undo / redo. */
export function ToolPalette({ ed }: { ed: RouteEditor }) {
  const canEdit = useCan("edit_maps");
  return (
    <div className="glass-2 absolute left-3 top-3 z-10 flex flex-col items-center gap-1 rounded-xl p-1.5" role="toolbar" aria-label="Route editor tools" aria-orientation="vertical">
      {TOOLS.map(({ tool, label, icon: Icon, hint }) => (
        <button
          key={tool}
          type="button"
          onClick={() => ed.setTool(tool)}
          title={`${label}: ${hint}`}
          aria-label={label}
          aria-pressed={ed.tool === tool}
          disabled={!canEdit}
          data-sfx="tick"
          className={cn(
            "flex h-10 w-10 items-center justify-center rounded-lg transition-colors disabled:opacity-40",
            ed.tool === tool ? "bg-accent text-accent-fg" : "text-muted hover:bg-panel-3 hover:text-fg",
          )}
        >
          <Icon className="h-5 w-5" aria-hidden />
        </button>
      ))}
      <span className="my-1 h-px w-7 bg-border" aria-hidden />
      <button type="button" onClick={ed.undo} disabled={!ed.canUndo} title="Undo (Ctrl+Z)" aria-label="Undo" className="flex h-10 w-10 items-center justify-center rounded-lg text-muted hover:bg-panel-3 hover:text-fg disabled:opacity-30">
        <Undo2 className="h-5 w-5" aria-hidden />
      </button>
      <button type="button" onClick={ed.redo} disabled={!ed.canRedo} title="Redo (Ctrl+Y)" aria-label="Redo" className="flex h-10 w-10 items-center justify-center rounded-lg text-muted hover:bg-panel-3 hover:text-fg disabled:opacity-30">
        <Redo2 className="h-5 w-5" aria-hidden />
      </button>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="grid grid-cols-[6.5rem_1fr] items-center gap-2 text-sm">
      <span className="text-muted">{label}</span>
      {children}
    </label>
  );
}

/** Text input that applies on Enter / blur (ids, numbers): no edit per keystroke. */
function Commit({ value, onCommit, type = "text", step }: { value: string; onCommit: (v: string) => void; type?: string; step?: string }) {
  const [draft, setDraft] = useState<string | null>(null);
  return (
    <input
      className={input}
      type={type}
      step={step}
      value={draft ?? value}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={() => {
        if (draft !== null && draft !== value) onCommit(draft);
        setDraft(null);
      }}
      onKeyDown={(e) => {
        if (e.key === "Enter") (e.target as HTMLInputElement).blur();
        if (e.key === "Escape") setDraft(null);
      }}
    />
  );
}

function num(v: string): number | null {
  const n = Number(v);
  return v.trim() !== "" && Number.isFinite(n) ? n : null;
}

function NodeProps({ ed, node }: { ed: RouteEditor; node: RouteNode }) {
  return (
    <div className="space-y-2">
      <Field label="Id">
        <Commit value={node.id} onCommit={(v) => ed.edit((g) => updateNode(g, node.id, { id: v })) && ed.select({ kind: "node", id: v })} />
      </Field>
      <Field label="Type">
        <select className={input} value={node.type ?? "waypoint"} onChange={(e) => ed.edit((g) => updateNode(g, node.id, { type: e.target.value as NodeType }))}>
          {NODE_TYPES.map((t) => (
            <option key={t}>{t}</option>
          ))}
        </select>
      </Field>
      <Field label="x / y (m)">
        <div className="grid grid-cols-2 gap-1">
          <Commit type="number" step="0.05" value={String(node.x)} onCommit={(v) => num(v) !== null && ed.edit((g) => updateNode(g, node.id, { x: num(v) ?? node.x }))} />
          <Commit type="number" step="0.05" value={String(node.y)} onCommit={(v) => num(v) !== null && ed.edit((g) => updateNode(g, node.id, { y: num(v) ?? node.y }))} />
        </div>
      </Field>
      <Field label="Heading (°)">
        <Commit
          type="number"
          step="5"
          value={node.heading == null ? "" : String(Math.round((node.heading * 180) / Math.PI))}
          onCommit={(v) =>
            ed.edit((g) => updateNode(g, node.id, { heading: v.trim() === "" ? null : (((num(v) ?? 0) * Math.PI) / 180) }))
          }
        />
      </Field>
      <p className="text-xs text-muted">Heading: the direction the AGV faces when it stops here (empty = any).</p>
      <Button size="sm" variant="danger" onClick={() => ed.edit((g) => deleteNode(g, node.id)) && ed.select(null)}>
        <Trash2 className="h-4 w-4" aria-hidden /> Delete node and its lanes
      </Button>
    </div>
  );
}

function LaneProps({ ed, lane }: { ed: RouteEditor; lane: RouteLane }) {
  const len = laneLength(ed.graph, lane);
  return (
    <div className="space-y-2">
      <Field label="Id">
        <Commit value={lane.id} onCommit={(v) => ed.edit((g) => updateLane(g, lane.id, { id: v })) && ed.select({ kind: "lane", id: v })} />
      </Field>
      <Field label="From → to">
        <span className="font-mono text-sm">
          {lane.from} → {lane.to} <span className="text-muted">({Number.isFinite(len) ? len.toFixed(2) : "?"} m)</span>
        </span>
      </Field>
      <Field label="Direction">
        <div className="flex gap-1">
          <select className={input} value={lane.direction ?? "two_way"} onChange={(e) => ed.edit((g) => updateLane(g, lane.id, { direction: e.target.value as RouteLane["direction"] }))}>
            <option value="two_way">two way</option>
            <option value="one_way">one way</option>
          </select>
          <Button size="sm" disabled={lane.direction !== "one_way"} onClick={() => ed.edit((g) => reverseLane(g, lane.id))} title="Reverse direction">
            ⇄
          </Button>
        </div>
      </Field>
      <Field label="Width (m)">
        <Commit
          type="number"
          step="0.1"
          value={String(lane.width_m)}
          onCommit={(v) => num(v) !== null && ed.edit((g) => updateLane(g, lane.id, { width_m: num(v) ?? lane.width_m }))}
        />
      </Field>
      <Field label="Speed (m/s)">
        <Commit
          type="number"
          step="0.05"
          value={String(lane.speed_limit)}
          onCommit={(v) => num(v) !== null && ed.edit((g) => updateLane(g, lane.id, { speed_limit: num(v) ?? lane.speed_limit }))}
        />
      </Field>
      <Field label="Passing">
        <input
          type="checkbox"
          className="h-4 w-4 justify-self-start"
          checked={lane.passing_allowed ?? false}
          onChange={(e) => ed.edit((g) => updateLane(g, lane.id, { passing_allowed: e.target.checked }))}
        />
      </Field>
      <Field label="Lock zone">
        <Commit
          value={lane.lock_zone_id ?? ""}
          onCommit={(v) => ed.edit((g) => updateLane(g, lane.id, { lock_zone_id: v.trim() === "" ? null : v.trim() }))}
        />
      </Field>
      <p className="text-xs text-muted">
        Width {LANE_WIDTH_MIN_M}-{LANE_WIDTH_MAX_M} m, speed {LANE_SPEED_MIN_M_S}-{LIMITS.maxSpeedMs} m/s. Overtaking needs passing and
        ≥ 3.6 m (two AGVs side by side). Lanes with the same lock zone form one mutually exclusive zone (intersections, narrow aisles).
      </p>
      <Button size="sm" variant="danger" onClick={() => ed.edit((g) => deleteLane(g, lane.id)) && ed.select(null)}>
        <Trash2 className="h-4 w-4" aria-hidden /> Delete lane
      </Button>
    </div>
  );
}

const VEHICLE_WIDTH_MIN_M = 0.1;
const VEHICLE_WIDTH_MAX_M = 3;

function SuggestCard({ ed }: { ed: RouteEditor }) {
  const canEdit = useCan("edit_maps");
  const [width, setWidth] = useState(String(AGV_WIDTH_M));
  const w = num(width);
  const ok = w !== null && w >= VEHICLE_WIDTH_MIN_M && w <= VEHICLE_WIDTH_MAX_M;
  const hasRoutes = (ed.graph.nodes?.length ?? 0) > 0;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Suggest routes</CardTitle>
      </CardHeader>
      <CardContent className="space-y-2 text-sm">
        <Field label="Vehicle width (m)">
          <input className={input} type="number" step="0.05" min={VEHICLE_WIDTH_MIN_M} max={VEHICLE_WIDTH_MAX_M} value={width} onChange={(e) => setWidth(e.target.value)} />
        </Field>
        <p className="text-xs text-muted">
          {ok
            ? `Lanes through the middle of the free floor, at least ${clearanceFor(w).toFixed(2)} m from anything the LiDAR saw. It cannot see things above or below its height: check the lanes yourself.`
            : `Enter a width from ${VEHICLE_WIDTH_MIN_M} to ${VEHICLE_WIDTH_MAX_M} m.`}
          {hasRoutes && " Replaces the routes shown now (Undo brings them back)."}
        </p>
        <Button className="w-full" disabled={!canEdit || !ok || ed.suggesting} onClick={() => ok && void ed.suggest(w)}>
          <WandSparkles className="h-4 w-4" aria-hidden /> {ed.suggesting ? "Working…" : "Suggest routes"}
        </Button>
      </CardContent>
    </Card>
  );
}

export function RouteEditorPanel({ ed, graphIds }: { ed: RouteEditor; graphIds: string[] }) {
  const canEdit = useCan("edit_maps");
  const agvList = useAgvRoster();
  const [newId, setNewId] = useState("");
  const [chosen, setChosen] = useState<Set<number>>(new Set());
  const [publishing, setPublishing] = useState(false);
  const [results, setResults] = useState<{ agvId: number; ok: boolean; text: string }[]>([]);
  const sel = ed.selection;
  const node = sel?.kind === "node" ? ed.graph.nodes?.find((n) => n.id === sel.id) : undefined;
  const lane = sel?.kind === "lane" ? ed.graph.lanes?.find((l) => l.id === sel.id) : undefined;
  const serverErrors = ed.server?.errors ?? [];
  const valid = ed.local.length === 0 && serverErrors.length === 0;

  const doPublish = async () => {
    setPublishing(true);
    const out = await ed.publish([...chosen]);
    setPublishing(false);
    if (out) {
      const rows = summarizePublish(out, (id) => agvList.find((a) => a.agv_id === id)?.name ?? `AGV ${id}`);
      setResults(rows);
      if (rows.every((r) => r.ok)) toast.ok(`${ed.graph.graph_id} v${out.version} published to ${rows.length} AGV(s)`);
    }
  };

  return (
    <div className="flex min-h-0 flex-col gap-3 overflow-y-auto" data-testid="route-editor">
      <Card>
        <CardHeader>
          <CardTitle>Route graph</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2 text-sm">
          <div className="flex items-center gap-1">
            <select className={input} value={graphIds.includes(ed.graph.graph_id) ? ed.graph.graph_id : ""} onChange={(e) => e.target.value && void ed.load(e.target.value)}>
              <option value="">{graphIds.includes(ed.graph.graph_id) ? "—" : `${ed.graph.graph_id} (new)`}</option>
              {graphIds.map((id) => (
                <option key={id}>{id}</option>
              ))}
            </select>
          </div>
          <div className="flex items-center gap-1">
            <input className={input} placeholder="new graph id" value={newId} onChange={(e) => setNewId(e.target.value)} />
            <Button
              size="sm"
              disabled={!canEdit || !ID_RE.test(newId) || graphIds.includes(newId)}
              onClick={() => {
                ed.startNew(newId);
                setNewId("");
              }}
              title="Start a new, empty graph on this map"
            >
              <FilePlus2 className="h-4 w-4" aria-hidden /> New
            </Button>
          </div>
          <div className="text-xs text-muted">
            {ed.baseVersion ? `based on v${ed.baseVersion}` : "not saved yet"} · {ed.graph.nodes?.length ?? 0} nodes · {ed.graph.lanes?.length ?? 0} lanes
            {ed.dirty && <span className="text-st-warning"> · unsaved changes</span>}
          </div>
        </CardContent>
      </Card>

      <SuggestCard ed={ed} />

      <Card>
        <CardHeader>
          <CardTitle>Edit</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2 text-sm">
          {ed.tool === "node" && (
            <Field label="New nodes">
              <select className={input} value={ed.nodeType} onChange={(e) => ed.setNodeType(e.target.value as NodeType)}>
                {NODE_TYPES.map((t) => (
                  <option key={t}>{t}</option>
                ))}
              </select>
            </Field>
          )}
          <p className="text-xs text-muted">
            {TOOLS.find((t) => t.tool === ed.tool)?.hint}. Drag a node to move it, shift-drag to pan, Delete removes the selection.
            {ed.laneFrom && <span className="text-fg"> Drawing a lane from {ed.laneFrom}…</span>}
          </p>
          <div className="border-t border-border pt-2">
            {node ? <NodeProps ed={ed} node={node} /> : lane ? <LaneProps ed={ed} lane={lane} /> : <p className="text-xs text-muted">Nothing selected.</p>}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Check, save, publish</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2 text-sm">
          <ul className="space-y-1.5 text-xs" aria-label="Validation">
            {[...ed.local, ...serverErrors.filter((e) => !ed.local.includes(e))].map((e) => (
              <li key={e} className="flex gap-2 rounded-lg border border-st-fault/40 bg-st-fault/10 p-2 text-fg">
                <CircleAlert className="mt-0.5 h-4 w-4 shrink-0 text-st-fault" aria-label="Error" />
                <span>{e}</span>
              </li>
            ))}
            {groupWarnings(ed.server?.warnings ?? []).map((w) => (
              <li key={w} className="flex gap-2 rounded-lg border border-st-warning/40 bg-st-warning/10 p-2 text-fg">
                <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-st-warning" aria-label="Warning" />
                <span>{w}</span>
              </li>
            ))}
            {valid && ed.server && (
              <li className="flex items-center gap-2 rounded-lg border border-st-running/40 bg-st-running/10 p-2 text-st-running">
                <CircleCheck className="h-4 w-4" aria-hidden /> Route graph is valid{(ed.graph.nodes?.length ?? 0) === 0 ? " (empty)" : ""}: ready to save and publish.
              </li>
            )}
          </ul>
          <Button className="w-full" variant="primary" disabled={!canEdit || ed.saving || !ed.dirty} onClick={() => void ed.save()}>
            <Save className="h-4 w-4" aria-hidden /> {ed.saving ? "Saving…" : `Save as v${ed.baseVersion + 1}`}
          </Button>
          <div className="space-y-1 border-t border-border pt-2">
            <div className="text-xs text-muted">Publish v{ed.baseVersion || "–"} to:</div>
            {agvList.map((a) => {
              const res = results.find((r) => r.agvId === a.agv_id);
              return (
                <label key={a.agv_id} className="flex min-h-9 items-center gap-2 rounded-md px-1 hover:bg-panel-2/60">
                  <input
                    type="checkbox"
                    checked={chosen.has(a.agv_id)}
                    disabled={!a.online}
                    onChange={(e) => {
                      const next = new Set(chosen);
                      if (e.target.checked) next.add(a.agv_id);
                      else next.delete(a.agv_id);
                      setChosen(next);
                    }}
                  />
                  <span className={cn("grow", !a.online && "text-muted")}>{a.name}</span>
                  {publishing && chosen.has(a.agv_id) && <Loader2 className="h-4 w-4 animate-spin text-muted" aria-label="Publishing" />}
                  {!publishing && res && (res.ok ? <CircleCheck className="h-4 w-4 text-st-running" aria-label="Published" /> : <CircleAlert className="h-4 w-4 text-st-fault" aria-label="Failed" />)}
                </label>
              );
            })}
            <Button
              className="w-full"
              variant="primary"
              disabled={!canEdit || publishing || ed.dirty || !ed.baseVersion || !valid || chosen.size === 0}
              onClick={() => void doPublish()}
              title={ed.dirty ? "Save first" : !valid ? "Fix the errors first" : undefined}
            >
              {publishing ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : <Send className="h-4 w-4" aria-hidden />} {publishing ? "Publishing…" : `Publish to ${chosen.size} AGV(s)`}
            </Button>
            {results.map((r) => (
              <div key={r.agvId} className={cn("text-xs", r.ok ? "text-st-running" : "text-st-fault")}>
                {r.text}
              </div>
            ))}
          </div>
        </CardContent>
      </Card>

      {ed.versions.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Versions</CardTitle>
          </CardHeader>
          <CardContent className="space-y-1 text-xs">
            {[...ed.versions]
              .sort((a, b) => b.version - a.version)
              .slice(0, 10)
              .map((v) => (
                <div key={v.version} className="flex items-center gap-2">
                  <span className="font-mono">v{v.version}</span>
                  <span className="text-muted">
                    {new Date(v.created_at * 1000).toLocaleString()} · {v.created_by}
                  </span>
                  <span className="flex-1" />
                  {v.version !== ed.baseVersion && (
                    <Button size="sm" variant="ghost" onClick={() => void ed.load(ed.graph.graph_id, v.version)} title="Load as working copy (save to roll back)">
                      <HistoryIcon className="h-3 w-3" aria-hidden /> load
                    </Button>
                  )}
                </div>
              ))}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
