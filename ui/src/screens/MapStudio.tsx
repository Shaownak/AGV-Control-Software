// Map Studio: maps on the PC (list, import, delete), SLAM on an AGV, publish a map to AGVs, navigation goals by
// clicking the map (P1.7), and the route-graph editor (P3.1: nodes, lanes, validation, versioned save, publish).
import { Bot, Crosshair, FileUp, Map as MapIcon, Play, Send, Square, Trash2, X } from "lucide-react";
import { useMemo, useState } from "react";

import { useCan } from "../api/permissions";
import { ApiError } from "../api/client";
import {
  sendGoal,
  startMapping,
  useDeleteMap,
  useImportMap,
  useMaps,
  usePublishMap,
  useRouteGraphForMap,
  useRouteGraphs,
  useStopMapping,
} from "../api/queries";
import { useAgvRoster, useTelemetry } from "../api/telemetry";
import type { MapMeta } from "../api/types";
import { Button } from "../components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card";
import { EmptyState, queryState } from "../components/ui/state";
import { Tabs } from "../design-system/Tabs";
import { ConfirmDialog } from "../components/ui/dialog";
import { cn } from "../lib/utils";
import { FleetMap, type MapPick } from "../map/FleetMap";
import { useMappingAgv } from "../map/liveMap";
import { useRouteEditor } from "../map/useRouteEditor";
import { runCommand } from "../hooks";
import { toast, useUi } from "../store";
import { autoMapView } from "./autoMap";
import { RouteEditorPanel, ToolPalette } from "./RouteEditorPanel";
import { describeGoal, goalBody, ID_PATTERN, readFileBase64, summarizePublish, validateImport, type Goal, type ImportForm } from "./mapStudioLogic";

const field = "h-9 w-full rounded-md border border-border bg-panel-2 px-2 text-sm text-fg outline-none focus:border-fg/45";

function errText(err: unknown): string {
  return err instanceof ApiError ? err.detail : String(err);
}

const useAgvOptions = useAgvRoster;

// ------------------------------------------------------------------ map list + import

function MapList({ selected, onSelect }: { selected: string | null; onSelect: (id: string | null) => void }) {
  const maps = useMaps();
  const del = useDeleteMap();
  const canEdit = useCan("edit_maps");
  const [confirm, setConfirm] = useState<MapMeta | null>(null);
  const list = maps.data ?? [];

  return (
    <Card className="flex min-h-0 flex-col">
      <CardHeader>
        <CardTitle>Maps on this PC</CardTitle>
      </CardHeader>
      <CardContent className="min-h-0 space-y-1 overflow-y-auto">
        {queryState(maps, {
          what: "the maps",
          isEmpty: (d) => d.length === 0,
          empty: <EmptyState icon={MapIcon} title="No maps yet." hint="Map the floor with an AGV (SLAM below) or import a map image." />,
        })}
        {list.map((m) => (
          <div
            key={m.map_id}
            className={cn("flex items-start gap-2 rounded-md border p-2", m.map_id === selected ? "border-fg/40 bg-panel-2" : "border-border")}
          >
            <button type="button" className="grow text-left" onClick={() => onSelect(m.map_id)} aria-pressed={m.map_id === selected}>
              <div className="flex items-center gap-1.5 font-medium">
                <MapIcon className="h-4 w-4 text-muted" aria-hidden /> {m.name || m.map_id}
              </div>
              <div className="text-xs text-muted">
                {m.map_id} · v{m.version} · {m.size_m[0].toFixed(1)} × {m.size_m[1].toFixed(1)} m · {Number(m.resolution_m.toFixed(4))} m/px
              </div>
              <div className="text-xs text-muted">
                {m.source_agv ? `SLAM on AGV ${m.source_agv}` : "imported"} by {m.created_by}
              </div>
            </button>
            {canEdit && (
              <Button size="icon" variant="ghost" aria-label={`Delete map ${m.map_id}`} onClick={() => setConfirm(m)}>
                <Trash2 className="h-4 w-4" />
              </Button>
            )}
          </div>
        ))}
        {canEdit && <ImportMap onImported={onSelect} />}
      </CardContent>
      <ConfirmDialog
        open={confirm !== null}
        onOpenChange={(o) => !o && setConfirm(null)}
        title={`Delete map ${confirm?.map_id ?? ""}?`}
        description="All versions of this map are deleted from the PC. Copies already published to AGVs stay on the AGVs."
        confirmLabel="Delete map"
        onConfirm={() => {
          if (!confirm) return;
          const id = confirm.map_id;
          del.mutate(id, {
            onSuccess: () => {
              toast.ok(`Map ${id} deleted`);
              if (selected === id) onSelect(null);
            },
            onError: (e) => toast.error(`Delete failed: ${errText(e)}`),
          });
        }}
      />
    </Card>
  );
}

function ImportMap({ onImported }: { onImported: (id: string) => void }) {
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState<ImportForm>({ mapId: "", name: "", resolution: "0.05", originX: "0", originY: "0", file: null });
  const [file, setFile] = useState<File | null>(null);
  const [tried, setTried] = useState(false);
  const imp = useImportMap();
  const errors = validateImport(form);
  const set = (patch: Partial<ImportForm>) => setForm((f) => ({ ...f, ...patch }));

  const submit = async () => {
    setTried(true);
    if (errors.length || !file) return;
    try {
      const image_base64 = await readFileBase64(file);
      const meta = await imp.mutateAsync({
        map_id: form.mapId,
        name: form.name,
        resolution_m: Number(form.resolution),
        origin_x: Number(form.originX),
        origin_y: Number(form.originY),
        image_base64,
      });
      toast.ok(`Imported ${meta.map_id} v${meta.version} (${meta.width} × ${meta.height} px)`);
      onImported(meta.map_id);
      setOpen(false);
      setTried(false);
    } catch (err) {
      toast.error(`Import failed: ${errText(err)}`);
    }
  };

  if (!open) {
    return (
      <Button className="mt-2 w-full" onClick={() => setOpen(true)}>
        <FileUp className="h-4 w-4" aria-hidden /> Import map image
      </Button>
    );
  }
  return (
    <div className="mt-2 space-y-2 rounded-md border border-border p-2 text-sm">
      <div className="flex items-center justify-between font-medium">
        Import map (ROS map_saver image + yaml values)
        <Button size="icon" variant="ghost" aria-label="Cancel import" onClick={() => setOpen(false)}>
          <X className="h-4 w-4" />
        </Button>
      </div>
      <input
        type="file"
        accept="image/png,image/x-portable-graymap,.pgm,.png"
        aria-label="Map image file"
        className="block w-full text-xs"
        onChange={(e) => {
          const f = e.target.files?.[0] ?? null;
          setFile(f);
          set({ file: f ? { name: f.name, size: f.size } : null, mapId: form.mapId || (f ? f.name.replace(/\.[^.]+$/, "").replace(/[^A-Za-z0-9_-]/g, "_").slice(0, 32) : "") });
        }}
      />
      <div className="grid grid-cols-2 gap-2">
        <label className="space-y-1">
          <span className="text-xs text-muted">Map id</span>
          <input className={field} value={form.mapId} onChange={(e) => set({ mapId: e.target.value })} />
        </label>
        <label className="space-y-1">
          <span className="text-xs text-muted">Name</span>
          <input className={field} value={form.name} onChange={(e) => set({ name: e.target.value })} />
        </label>
        <label className="space-y-1">
          <span className="text-xs text-muted">Resolution (m/px)</span>
          <input className={field} inputMode="decimal" value={form.resolution} onChange={(e) => set({ resolution: e.target.value })} />
        </label>
        <div className="grid grid-cols-2 gap-1">
          <label className="space-y-1">
            <span className="text-xs text-muted">Origin x (m)</span>
            <input className={field} inputMode="decimal" value={form.originX} onChange={(e) => set({ originX: e.target.value })} />
          </label>
          <label className="space-y-1">
            <span className="text-xs text-muted">Origin y (m)</span>
            <input className={field} inputMode="decimal" value={form.originY} onChange={(e) => set({ originY: e.target.value })} />
          </label>
        </div>
      </div>
      {tried && errors.length > 0 && (
        <ul className="list-disc pl-5 text-xs text-st-fault" role="alert">
          {errors.map((e) => (
            <li key={e}>{e}</li>
          ))}
        </ul>
      )}
      <Button variant="primary" className="w-full" disabled={imp.isPending} onClick={() => void submit()}>
        {imp.isPending ? "Importing…" : "Import"}
      </Button>
    </div>
  );
}

// ------------------------------------------------------------------ SLAM

function MappingCard({ mappingOn, onSaved }: { mappingOn: number | null; onSaved: (id: string) => void }) {
  const agvs = useAgvOptions();
  const canEdit = useCan("edit_maps");
  const stop = useStopMapping();
  const [agvId, setAgvId] = useState<number | null>(null);
  const [mapId, setMapId] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmAuto, setConfirmAuto] = useState(false);
  const idOk = ID_PATTERN.test(mapId);
  const target = mappingOn ?? agvId; // the AGV that maps, or the one picked in the list
  const selfDriving = useTelemetry((s) => target != null && (s.agvs[target]?.info?.capabilities ?? []).includes("nav2"));
  const phase = useTelemetry((s) => (mappingOn == null ? undefined : s.agvs[mappingOn]?.status?.auto_map));
  const note = useTelemetry((s) => (mappingOn == null ? undefined : s.agvs[mappingOn]?.status?.auto_map_note));
  const auto = autoMapView(phase, note);

  const start = async (agvId: number | null, auto = false) => {
    if (agvId == null) return;
    setBusy(true);
    try {
      const reply = await startMapping(agvId, auto);
      if (reply.ok) {
        toast.ok(auto
          ? `AGV ${agvId} maps by itself now. Keep this app open and stay within reach of its power switch.`
          : `Mapping started on AGV ${agvId}. Drive it around the area (Manual Drive), then save.`);
      } else toast.error(`AGV ${agvId}: ${reply.message}`);
    } catch (err) {
      toast.error(`Start mapping failed: ${errText(err)}`);
    } finally {
      setBusy(false);
    }
  };
  const save = () => {
    if (mappingOn == null || !idOk) return;
    stop.mutate(
      { agvId: mappingOn, mapId, name },
      {
        onSuccess: (meta) => {
          toast.ok(`Saved ${meta.map_id} v${meta.version} from AGV ${mappingOn}. Next: Route editor → Suggest routes`);
          onSaved(meta.map_id);
        },
        onError: (e) => toast.error(`Saving the map failed: ${errText(e)}`),
      },
    );
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Mapping (SLAM)</CardTitle>
        {mappingOn != null && <span className="text-xs font-semibold text-st-running">● mapping on AGV {mappingOn}</span>}
      </CardHeader>
      <CardContent className="space-y-2">
        {!canEdit && <p className="text-sm text-muted">Mapping needs an engineer or admin.</p>}
        {mappingOn == null ? (
          <>
            <select className={field} value={agvId ?? ""} onChange={(e) => setAgvId(e.target.value ? Number(e.target.value) : null)} aria-label="AGV for mapping" disabled={!canEdit}>
              <option value="">Choose an AGV…</option>
              {agvs.map((a) => (
                <option key={a.agv_id} value={a.agv_id} disabled={!a.online}>
                  {a.name}
                  {a.online ? "" : " (offline)"}
                </option>
              ))}
            </select>
            <Button className="w-full" variant="primary" disabled={!canEdit || agvId == null || busy} onClick={() => void start(agvId)}>
              <Play className="h-4 w-4" aria-hidden /> Start mapping
            </Button>
          </>
        ) : (
          <>
            {auto ? (
              <p role="status" className={cn("text-xs", auto.tone === "warn" ? "text-st-paused" : auto.tone === "ok" ? "text-st-running" : "text-fg")}>
                {auto.text}
              </p>
            ) : (
              <p className="text-xs text-muted">Drive it around in Manual Drive. The map keeps growing while you are on other screens; come back here to save it.</p>
            )}
            {auto?.driving && (
              <Button className="w-full" variant="danger" onClick={() => void runCommand({ agvId: mappingOn, command: "cancel_mission" }, `AGV ${mappingOn}: auto mapping stopped, the map so far is kept`)}>
                <Square className="h-4 w-4" aria-hidden /> Stop driving, keep the map
              </Button>
            )}
            <div className="grid grid-cols-2 gap-2">
              <input className={field} placeholder="map id, e.g. hall_a" value={mapId} onChange={(e) => setMapId(e.target.value)} aria-label="New map id" />
              <input className={field} placeholder="name (optional)" value={name} onChange={(e) => setName(e.target.value)} aria-label="New map name" />
            </div>
            {mapId && !idOk && <p className="text-xs text-st-fault">Letters, digits, _ or -, max 32.</p>}
            <Button className="w-full" variant="success" disabled={!idOk || stop.isPending} onClick={save}>
              <Square className="h-4 w-4" aria-hidden /> {stop.isPending ? "Saving…" : "Stop and save map"}
            </Button>
          </>
        )}
        {selfDriving && !auto?.driving && (
          <Button className="w-full" disabled={!canEdit || busy} onClick={() => setConfirmAuto(true)}>
            <Bot className="h-4 w-4" aria-hidden /> {mappingOn == null ? "Auto map (drives by itself)" : "Continue by itself"}
          </Button>
        )}
      </CardContent>
      <ConfirmDialog
        open={confirmAuto}
        onOpenChange={setConfirmAuto}
        title={`Let AGV ${target ?? ""} drive by itself?`}
        description={
          <>
            <p>It drives slowly to every place it has not seen yet, then stops. Before you start:</p>
            <ul className="mt-2 list-disc space-y-1 pl-5">
              <li>One flat floor: block stairs, steps and drops. It cannot see them.</li>
              <li>Pick up cables and anything lower or higher than its LiDAR. It cannot see those either.</li>
              <li>Keep people and pets out, and stay within reach of its motor power switch.</li>
              <li>Keep this app open. It stops if the app closes.</li>
              <li>Its motors must be on: Fleet, click the AGV, Enable motion.</li>
            </ul>
          </>
        }
        confirmLabel="Start driving"
        onConfirm={() => void start(target, true)}
      />
    </Card>
  );
}

// ------------------------------------------------------------------ publish

function PublishCard({ map }: { map: MapMeta | null }) {
  const agvs = useAgvOptions();
  const canEdit = useCan("edit_maps");
  const pub = usePublishMap();
  const [chosen, setChosen] = useState<Set<number>>(new Set());
  const [activate, setActivate] = useState(true);
  const nameOf = (id: number) => agvs.find((a) => a.agv_id === id)?.name ?? `AGV ${id}`;
  const toggle = (id: number) =>
    setChosen((s) => {
      const next = new Set(s);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const lines = pub.data ? summarizePublish(pub.data, nameOf) : [];

  return (
    <Card>
      <CardHeader>
        <CardTitle>Publish map</CardTitle>
      </CardHeader>
      <CardContent className="space-y-2 text-sm">
        {!map ? (
          <p className="text-muted">Select a map first.</p>
        ) : (
          <>
            <p className="text-muted">
              Send <span className="font-medium text-fg">{map.map_id} v{map.version}</span> to:
            </p>
            <div className="grid grid-cols-2 gap-1">
              {agvs.map((a) => (
                <label key={a.agv_id} className={cn("flex items-center gap-2", !a.online && "opacity-50")}>
                  <input type="checkbox" checked={chosen.has(a.agv_id)} onChange={() => toggle(a.agv_id)} disabled={!a.online || !canEdit} />
                  {a.name}
                </label>
              ))}
            </div>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={activate} onChange={(e) => setActivate(e.target.checked)} disabled={!canEdit} />
              Make it the AGVs' active map
            </label>
            <Button
              className="w-full"
              variant="primary"
              disabled={!canEdit || chosen.size === 0 || pub.isPending}
              onClick={() =>
                pub.mutate(
                  { mapId: map.map_id, agvIds: [...chosen], activate },
                  { onError: (e) => toast.error(`Publish failed: ${errText(e)}`) },
                )
              }
            >
              <Send className="h-4 w-4" aria-hidden /> {pub.isPending ? "Publishing…" : `Publish to ${chosen.size} AGV${chosen.size === 1 ? "" : "s"}`}
            </Button>
            {lines.length > 0 && (
              <ul className="space-y-0.5 text-xs" aria-label="Publish results">
                {lines.map((l) => (
                  <li key={l.agvId} className={l.ok ? "text-st-running" : "text-st-fault"}>
                    {l.ok ? "✓" : "✗"} {l.text}
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}

// ------------------------------------------------------------------ navigation goal

function GoalCard({ goal, onClear }: { goal: Goal | null; onClear: () => void }) {
  const agvs = useAgvOptions();
  // Start with the AGV selected elsewhere in the app (Fleet list, map, Manual Drive).
  const [agvId, setAgvIdLocal] = useState<number | null>(() => useUi.getState().selected);
  const setAgvId = (id: number | null) => {
    setAgvIdLocal(id);
    useUi.getState().select(id);
  };
  const [busy, setBusy] = useState(false);

  const send = async () => {
    if (agvId == null || !goal) return;
    setBusy(true);
    try {
      const out = await sendGoal(agvId, goalBody(goal));
      if (out.reply.ok) toast.ok(`AGV ${agvId}: going to ${describeGoal(goal)}`);
      else toast.error(`AGV ${agvId}: ${out.reply.message}`);
      for (const w of out.warnings ?? []) toast.info(w);
    } catch (err) {
      toast.error(`Goal rejected: ${errText(err)}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Navigation goal</CardTitle>
      </CardHeader>
      <CardContent className="space-y-2 text-sm">
        <p className="text-muted">Click the map to set a goal, drag to give it a heading, or click a route node. Shift-drag pans.</p>
        <select className={field} value={agvId ?? ""} onChange={(e) => setAgvId(e.target.value ? Number(e.target.value) : null)} aria-label="AGV for the goal">
          <option value="">Choose an AGV…</option>
          {agvs.map((a) => (
            <option key={a.agv_id} value={a.agv_id} disabled={!a.online}>
              {a.name}
              {a.online ? "" : " (offline)"}
            </option>
          ))}
        </select>
        <div className="flex items-center gap-2 rounded-md bg-panel-2 px-2 py-1.5">
          <Crosshair className="h-4 w-4 text-st-warning" aria-hidden />
          <span className="grow font-mono text-xs">{goal ? describeGoal(goal) : "no goal set"}</span>
          {goal && (
            <Button size="icon" variant="ghost" aria-label="Clear goal" onClick={onClear}>
              <X className="h-4 w-4" />
            </Button>
          )}
        </div>
        <Button className="w-full" variant="primary" disabled={!goal || agvId == null || busy} onClick={() => void send()}>
          <Send className="h-4 w-4" aria-hidden /> Send goal
        </Button>
      </CardContent>
    </Card>
  );
}

// ------------------------------------------------------------------ screen

export function MapStudio() {
  const maps = useMaps();
  // From the AGV's own status, so it is still known after driving on another screen or restarting the app.
  const mappingOn = useMappingAgv(true);
  const mappingName = useTelemetry((s) => (mappingOn == null ? "" : (s.agvs[mappingOn]?.name ?? `AGV ${mappingOn}`)));
  const [selected, setSelected] = useState<string | null>(null);
  const [goal, setGoal] = useState<Goal | null>(null);
  const effective = selected ?? maps.data?.[0]?.map_id ?? null;
  const meta = maps.data?.find((m) => m.map_id === effective) ?? null;
  const graph = useRouteGraphForMap(effective);
  const [mode, setMode] = useState<"maps" | "routes">("maps");
  const graphs = useRouteGraphs();
  const graphIds = useMemo(() => (graphs.data ?? []).map((g) => g.doc_id).sort(), [graphs.data]);
  const mapGraphId = (graphs.data ?? []).find((g) => g.ref_id === effective)?.doc_id ?? null;
  const editor = useRouteEditor(mode === "routes" ? effective : null, mode === "routes" ? mapGraphId : null);
  const editing = mode === "routes" && !!effective;
  // Ids of nodes / lanes named in validation messages: errors red, warnings amber on the map.
  const errorText = [...editor.local, ...(editor.server?.errors ?? [])].join(" ");
  const warnText = (editor.server?.warnings ?? []).join(" ");
  const editorHooks = useMemo(() => {
    const idsIn = (text: string) => {
      const tokens = new Set(text.split(/[^A-Za-z0-9_.-]+/).filter(Boolean));
      const ids = new Set<string>();
      for (const n of editor.graph.nodes ?? []) if (tokens.has(n.id)) ids.add(n.id);
      for (const l of editor.graph.lanes ?? []) if (tokens.has(l.id)) ids.add(l.id);
      return ids;
    };
    return { ...editor.mapHooks, problems: idsIn(errorText), warnings: idsIn(warnText) };
  }, [editor.mapHooks, editor.graph, errorText, warnText]);

  return (
    <div className="grid h-full min-h-0 grid-cols-[15rem_minmax(0,1fr)_18.5rem] gap-3 p-3 2xl:grid-cols-[18rem_minmax(0,1fr)_22rem]">
      <MapList selected={effective} onSelect={setSelected} />
      <div className="flex min-h-0 flex-col gap-2">
        <div className="flex items-center gap-3 text-sm text-muted">
          <span className="flex shrink-0 items-center gap-2 whitespace-nowrap rounded-lg border border-border bg-panel-2/60 px-3 py-1.5 font-medium text-fg">
            <span className="h-2 w-2 rounded-full bg-fg/70" aria-hidden />
            {mappingOn != null && !editing ? `Live map · ${mappingName}` : meta ? `${meta.name || meta.map_id} · v${meta.version}` : "No map selected"}
          </span>
          {meta && (mappingOn == null || editing) && (
            <span className="hidden whitespace-nowrap font-mono text-xs 2xl:inline">
              {meta.size_m[0].toFixed(1)} × {meta.size_m[1].toFixed(1)} m · {Number(meta.resolution_m.toFixed(4))} m/px
            </span>
          )}
          {!editing && mappingOn == null && graph.data && (
            <span className="hidden truncate xl:inline">
              Route graph {graph.data.graph_id} v{graph.data.version}
            </span>
          )}
          <span className="flex-1" />
          <Tabs
            size="sm"
            label="Map Studio mode"
            value={mode}
            onChange={setMode}
            items={[
              { id: "maps", label: "Maps & goals" },
              { id: "routes", label: "Route editor", disabled: !effective },
            ]}
          />
        </div>
        <div className="relative min-h-0 grow">
          <FleetMap
            className="h-full"
            live={editing ? null : mappingOn}
            map={effective ? { id: effective, version: meta?.version } : null}
            graph={editing ? editor.graph : (graph.data ?? null)}
            goal={editing ? null : goal}
            onPick={editing ? undefined : (p: MapPick) => setGoal({ x: p.x, y: p.y, theta: p.theta, nodeId: p.nodeId })}
            editor={editing ? editorHooks : undefined}
            toolbar={false}
          />
          {editing && <ToolPalette ed={editor} />}
          {editing && (
            <div className="glass-2 pointer-events-none absolute bottom-3 left-1/2 flex -translate-x-1/2 items-center gap-3 whitespace-nowrap rounded-full px-4 py-1.5 text-xs text-muted">
              <span>Wheel: zoom</span>
              <span>Shift-drag: pan</span>
              <span>0.05 m snap</span>
              <span className="flex items-center gap-1"><span className="h-1.5 w-4 rounded bg-[#a78bfa]" aria-hidden /> lock zone</span>
              <span className="flex items-center gap-1"><span className="h-1.5 w-4 rounded border border-[#22c55e]" aria-hidden /> passing</span>
            </div>
          )}
        </div>
      </div>
      {editing ? (
        <RouteEditorPanel ed={editor} graphIds={graphIds} />
      ) : (
        <div className="flex min-h-0 flex-col gap-3 overflow-y-auto">
          <MappingCard mappingOn={mappingOn} onSaved={setSelected} />
          <PublishCard map={meta} />
          <GoalCard goal={goal} onClear={() => setGoal(null)} />
        </div>
      )}
    </div>
  );
}
