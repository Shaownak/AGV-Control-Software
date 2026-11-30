// Side panel of the Map Studio route editor: tools, properties of the selection, validation, save, publish, versions.
import { CircleDot, FilePlus2, History as HistoryIcon, MousePointer2, Redo2, Save, Send, Spline, Trash2, Undo2 } from "lucide-react";
import { useState } from "react";

import { useCan } from "../api/permissions";
import { useTelemetry } from "../api/telemetry";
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
  LANE_SPEED_MIN_M_S,
  LANE_WIDTH_MAX_M,
  LANE_WIDTH_MIN_M,
  reverseLane,
  updateLane,
  updateNode,
  type NodeType,
} from "../map/graphEdit";
import type { RouteEditor, Tool } from "../map/useRouteEditor";
import { toast } from "../store";
import { summarizePublish } from "./mapStudioLogic";

const NODE_TYPES: NodeType[] = ["waypoint", "station", "charger", "dock"];
const TOOLS: { tool: Tool; label: string; icon: typeof MousePointer2; hint: string }[] = [
  { tool: "select", label: "Select", icon: MousePointer2, hint: "Click to select, drag nodes to move them" },
  { tool: "node", label: "Node", icon: CircleDot, hint: "Click empty floor to add a node" },
  { tool: "lane", label: "Lane", icon: Spline, hint: "Click node, then node: a lane (keeps going from the last node; Esc stops)" },
];

const input = "h-8 w-full rounded-md border border-border bg-panel-2 px-2 text-sm";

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

export function RouteEditorPanel({ ed, graphIds }: { ed: RouteEditor; graphIds: string[] }) {
  const canEdit = useCan("edit_maps");
  const agvs = useTelemetry((s) => s.agvs);
  const [newId, setNewId] = useState("");
  const [chosen, setChosen] = useState<Set<number>>(new Set());
  const [publishing, setPublishing] = useState(false);
  const [results, setResults] = useState<{ agvId: number; ok: boolean; text: string }[]>([]);
  const sel = ed.selection;
  const node = sel?.kind === "node" ? ed.graph.nodes?.find((n) => n.id === sel.id) : undefined;
  const lane = sel?.kind === "lane" ? ed.graph.lanes?.find((l) => l.id === sel.id) : undefined;
  const serverErrors = ed.server?.errors ?? [];
  const valid = ed.local.length === 0 && serverErrors.length === 0;
  const agvList = Object.values(agvs).sort((a, b) => a.agv_id - b.agv_id);

  const doPublish = async () => {
    setPublishing(true);
    const out = await ed.publish([...chosen]);
    setPublishing(false);
    if (out) {
      const rows = summarizePublish(out, (id) => agvs[id]?.name ?? `AGV ${id}`);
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

      <Card>
        <CardHeader>
          <CardTitle>Edit</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2 text-sm">
          <div className="flex gap-1">
            {TOOLS.map(({ tool, label, icon: Icon, hint }) => (
              <Button key={tool} size="sm" variant={ed.tool === tool ? "primary" : "default"} onClick={() => ed.setTool(tool)} title={hint} aria-pressed={ed.tool === tool} disabled={!canEdit}>
                <Icon className="h-4 w-4" aria-hidden /> {label}
              </Button>
            ))}
            <span className="flex-1" />
            <Button size="sm" variant="ghost" onClick={ed.undo} disabled={!ed.canUndo} title="Undo (Ctrl+Z)" aria-label="Undo">
              <Undo2 className="h-4 w-4" aria-hidden />
            </Button>
            <Button size="sm" variant="ghost" onClick={ed.redo} disabled={!ed.canRedo} title="Redo (Ctrl+Y)" aria-label="Redo">
              <Redo2 className="h-4 w-4" aria-hidden />
            </Button>
          </div>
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
          <ul className="space-y-1 text-xs" aria-label="Validation">
            {[...ed.local, ...serverErrors.filter((e) => !ed.local.includes(e))].map((e) => (
              <li key={e} className="text-red-400">
                ✗ {e}
              </li>
            ))}
            {(ed.server?.warnings ?? []).map((w) => (
              <li key={w} className="text-st-warning">
                ! {w}
              </li>
            ))}
            {valid && ed.server && <li className="text-st-running">✓ valid{(ed.graph.nodes?.length ?? 0) === 0 ? " (empty)" : ""}</li>}
          </ul>
          <Button className="w-full" variant="primary" disabled={!canEdit || ed.saving || !ed.dirty} onClick={() => void ed.save()}>
            <Save className="h-4 w-4" aria-hidden /> {ed.saving ? "Saving…" : `Save as v${ed.baseVersion + 1}`}
          </Button>
          <div className="space-y-1 border-t border-border pt-2">
            <div className="text-xs text-muted">Publish v{ed.baseVersion || "–"} to:</div>
            {agvList.map((a) => (
              <label key={a.agv_id} className="flex items-center gap-2">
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
                <span className={cn(!a.online && "text-muted")}>{a.name}</span>
              </label>
            ))}
            <Button
              className="w-full"
              disabled={!canEdit || publishing || ed.dirty || !ed.baseVersion || !valid || chosen.size === 0}
              onClick={() => void doPublish()}
              title={ed.dirty ? "Save first" : !valid ? "Fix the errors first" : undefined}
            >
              <Send className="h-4 w-4" aria-hidden /> Publish to {chosen.size} AGV(s)
            </Button>
            {results.map((r) => (
              <div key={r.agvId} className={cn("text-xs", r.ok ? "text-st-running" : "text-red-400")}>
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
