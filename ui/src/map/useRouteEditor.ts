// State of the Map Studio route editor, shared by the map (FleetMap `editor` hooks) and the side panel.
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ApiError, api } from "../api/client";
import { useAuth } from "../api/auth";
import { mapKeys } from "../api/queries";
import { useTelemetry } from "../api/telemetry";
import type { DocInfo } from "../api/types";
import type { components } from "../generated/api";
import type { RouteGraph } from "../generated/fleet_api";
import { toast } from "../store";
import type { GraphEditorHooks } from "./FleetMap";
import {
  addLane,
  addNode,
  commit,
  deleteSelection,
  emptyGraph,
  history,
  localIssues,
  moveNode,
  redo,
  undo,
  type History,
  type NodeType,
  type Selection,
} from "./graphEdit";
import { fetchMapPixels } from "./mapData";
import { suggestRoutes } from "./suggestRoutes";

type ValidationOut = components["schemas"]["ValidationOut"];
type DocSaved = components["schemas"]["DocSaved"];
type PublishOut = components["schemas"]["PublishOut"];

export type Tool = "select" | "node" | "lane";
export const VALIDATE_DEBOUNCE_MS = 600;

function errorText(err: unknown): string {
  if (err instanceof ApiError) return err.detail;
  return err instanceof Error ? err.message : String(err);
}

/** A stored graph (latest or a given version) and the latest version number (the base for the next save). */
async function fetchGraph(graphId: string, version?: number): Promise<{ doc: RouteGraph; latest: number }> {
  const path = `/route-graphs/${encodeURIComponent(graphId)}`;
  const doc = await api<RouteGraph>(version ? `${path}?version=${version}` : path);
  const latest = version ? (await api<RouteGraph>(path)).version : doc.version;
  return { doc, latest };
}

function typing(e: KeyboardEvent): boolean {
  const t = e.target as HTMLElement | null;
  return !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable);
}

export interface RouteEditor {
  graph: RouteGraph;
  /** Version the working copy is based on (0 = never saved). */
  baseVersion: number;
  dirty: boolean;
  tool: Tool;
  setTool: (t: Tool) => void;
  nodeType: NodeType;
  setNodeType: (t: NodeType) => void;
  selection: Selection;
  select: (s: Selection) => void;
  laneFrom: string | null;
  /** Apply an edit (one undo step). Errors from the edit (e.g. a taken id) become a toast. */
  edit: (fn: (g: RouteGraph) => RouteGraph) => boolean;
  /** Replace the working copy with routes made from the free floor of the map (one undo step, nothing is saved). */
  suggest: (vehicleWidthM: number) => Promise<void>;
  suggesting: boolean;
  canUndo: boolean;
  canRedo: boolean;
  undo: () => void;
  redo: () => void;
  local: string[];
  server: ValidationOut | null;
  saving: boolean;
  save: () => Promise<boolean>;
  publish: (agvIds: number[]) => Promise<PublishOut | null>;
  /** Load a graph (latest or a given version) or start a new one; discards unsaved edits. */
  load: (graphId: string, version?: number) => Promise<void>;
  startNew: (graphId: string) => void;
  versions: DocInfo[];
  mapHooks: GraphEditorHooks;
}

export function useRouteEditor(mapId: string | null, initialGraphId: string | null): RouteEditor {
  const qc = useQueryClient();
  const [hist, setHist] = useState<History>(() => history(emptyGraph(initialGraphId ?? mapId ?? "graph", mapId ?? "")));
  const [baseVersion, setBaseVersion] = useState(0);
  const [saved, setSaved] = useState<RouteGraph | null>(null);
  const [tool, setTool] = useState<Tool>("node");
  const [nodeType, setNodeType] = useState<NodeType>("waypoint");
  const [selection, setSelection] = useState<Selection>(null);
  const [laneFrom, setLaneFrom] = useState<string | null>(null);
  const [server, setServer] = useState<ValidationOut | null>(null);
  const [saving, setSaving] = useState(false);
  const [versions, setVersions] = useState<DocInfo[]>([]);
  const dragBase = useRef<RouteGraph | null>(null);
  const graph = hist.present;
  const graphRef = useRef(graph); // latest graph for event handlers (ids of new items are needed at once)
  useEffect(() => {
    graphRef.current = graph;
  });

  const edit = useCallback((fn: (g: RouteGraph) => RouteGraph): boolean => {
    try {
      setHist((h) => commit(h, fn(h.present)));
      return true;
    } catch (err) {
      toast.error(errorText(err));
      return false;
    }
  }, []);

  const [suggesting, setSuggesting] = useState(false);
  const openMap = useRef(mapId);
  useEffect(() => {
    openMap.current = mapId;
  });
  const suggest = useCallback(
    async (vehicleWidthM: number) => {
      const token = useAuth.getState().token;
      if (!mapId || !token) return;
      setSuggesting(true);
      try {
        const map = await fetchMapPixels(mapId, token);
        if (openMap.current !== mapId) return; // another map was opened meanwhile
        if (!map) throw new Error(`map ${mapId} could not be loaded`);
        // Routes belong where the AGV can get to: around an AGV on this map, else where its SLAM started (0, 0).
        const seeds = Object.values(useTelemetry.getState().agvs).flatMap((a): [number, number][] =>
          a.online && a.status?.map_id === mapId && a.status.pose ? [[a.status.pose.x ?? 0, a.status.pose.y ?? 0]] : [],
        );
        if (map.meta.source_agv != null) seeds.push([0, 0]);
        const out = suggestRoutes({ rgba: map.img.data, width: map.img.width, height: map.img.height, meta: map.meta, vehicleWidthM, seeds });
        if (!out.ok) {
          toast.error(out.reason);
          return;
        }
        edit((g) => ({ ...g, nodes: out.nodes, lanes: out.lanes }));
        setSelection(null);
        setLaneFrom(null);
        setTool("select");
        toast.ok(`Suggested ${out.lanes.length} lane${out.lanes.length === 1 ? "" : "s"}. Check them, then save.`);
      } catch (err) {
        toast.error(`No suggestion: ${errorText(err)}`);
      } finally {
        setSuggesting(false);
      }
    },
    [mapId, edit],
  );

  const refreshVersions = useCallback(async (graphId: string) => {
    try {
      setVersions(await api<DocInfo[]>(`/route-graphs/${encodeURIComponent(graphId)}/versions`));
    } catch {
      setVersions([]);
    }
  }, []);

  const applyLoaded = useCallback(
    (graphId: string, doc: RouteGraph, latest: number, version?: number) => {
      setHist(history(doc));
      setSaved(version ? null : doc);
      setBaseVersion(latest);
      setSelection(null);
      setLaneFrom(null);
      void refreshVersions(graphId);
      if (version) toast.info(`v${version} loaded as a working copy: save it to make it the newest version`);
    },
    [refreshVersions],
  );

  const load = useCallback(
    async (graphId: string, version?: number) => {
      try {
        const { doc, latest } = await fetchGraph(graphId, version);
        applyLoaded(graphId, doc, latest, version);
      } catch (err) {
        toast.error(`could not load ${graphId}: ${errorText(err)}`);
      }
    },
    [applyLoaded],
  );

  const startNew = useCallback(
    (graphId: string) => {
      setHist(history(emptyGraph(graphId, mapId ?? "")));
      setSaved(null);
      setBaseVersion(0);
      setSelection(null);
      setLaneFrom(null);
      setVersions([]);
    },
    [mapId],
  );

  // Another map (or graph) opened: reset during render (React's pattern for state derived from props), then load
  // the stored graph asynchronously.
  const openKey = `${mapId ?? ""}|${initialGraphId ?? ""}`;
  const [openedKey, setOpenedKey] = useState(openKey);
  if (openKey !== openedKey) {
    setOpenedKey(openKey);
    setHist(history(emptyGraph(initialGraphId ?? mapId ?? "graph", mapId ?? "")));
    setSaved(null);
    setBaseVersion(0);
    setSelection(null);
    setLaneFrom(null);
    setVersions([]);
  }
  useEffect(() => {
    if (!initialGraphId) return;
    let stale = false; // another map opened before the answer came
    fetchGraph(initialGraphId)
      .then(({ doc, latest }) => {
        if (!stale) applyLoaded(initialGraphId, doc, latest);
      })
      .catch((err: unknown) => toast.error(`could not load ${initialGraphId}: ${errorText(err)}`));
    return () => {
      stale = true;
    };
  }, [initialGraphId, applyLoaded]);

  // Server validation (also checks nodes against the map), debounced while editing.
  useEffect(() => {
    const timer = setTimeout(() => {
      api<ValidationOut>("/route-graphs/validate", { method: "POST", body: { doc: graph } })
        .then(setServer)
        .catch((err: unknown) => setServer({ ok: false, errors: [errorText(err)], warnings: [] }));
    }, VALIDATE_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [graph]);

  const save = useCallback(async (): Promise<boolean> => {
    setSaving(true);
    try {
      const out = await api<DocSaved>(`/route-graphs/${encodeURIComponent(graph.graph_id)}`, {
        method: "PUT",
        body: { doc: graph, base_version: baseVersion || null },
      });
      const doc = out.doc as unknown as RouteGraph;
      setHist((h) => ({ ...h, present: doc }));
      setSaved(doc);
      setBaseVersion(out.version);
      setServer(out.validation);
      void qc.invalidateQueries({ queryKey: mapKeys.routeGraphs });
      void refreshVersions(graph.graph_id);
      if (out.validation.ok) toast.ok(`${graph.graph_id} v${out.version} saved`);
      else toast.info(`${graph.graph_id} v${out.version} saved as a draft (fix the errors before publishing)`);
      return true;
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) toast.error(`${err.detail}: reload it, then redo your change`);
      else toast.error(`save failed: ${errorText(err)}`);
      return false;
    } finally {
      setSaving(false);
    }
  }, [graph, baseVersion, qc, refreshVersions]);

  const publish = useCallback(
    async (agvIds: number[]): Promise<PublishOut | null> => {
      try {
        return await api<PublishOut>(`/route-graphs/${encodeURIComponent(graph.graph_id)}/publish`, {
          method: "POST",
          body: { agv_ids: agvIds, version: baseVersion, activate: true },
        });
      } catch (err) {
        toast.error(`publish failed: ${errorText(err)}`);
        return null;
      }
    },
    [graph.graph_id, baseVersion],
  );

  const doUndo = useCallback(() => setHist(undo), []);
  const doRedo = useCallback(() => setHist(redo), []);

  // Keyboard: Delete removes the selection, Ctrl+Z / Ctrl+Y undo / redo, Esc ends a lane or clears the selection.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (typing(e)) return;
      if ((e.key === "Delete" || e.key === "Backspace") && selection) {
        e.preventDefault();
        edit((g) => deleteSelection(g, selection));
        setSelection(null);
      } else if (e.key === "Escape") {
        setLaneFrom(null);
        setSelection(null);
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (e.shiftKey) doRedo();
        else doUndo();
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") {
        e.preventDefault();
        doRedo();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selection, edit, doUndo, doRedo]);

  const mapHooks = useMemo<GraphEditorHooks>(
    () => ({
      selection,
      laneFrom,
      onNodeDrag: (id, x, y, done) => {
        // Live move while dragging; one undo step for the whole drag.
        setHist((h) => {
          dragBase.current ??= h.present;
          const moved = moveNode(h.present, id, x, y);
          if (!done) return { ...h, present: moved };
          const base = dragBase.current;
          dragBase.current = null;
          return { past: [...h.past, base].slice(-100), present: moved, future: [] };
        });
        setSelection({ kind: "node", id });
      },
      onClick: ({ x, y, nodeId, laneId }) => {
        if (tool === "lane") {
          if (!nodeId) {
            setLaneFrom(null);
            return;
          }
          if (laneFrom && laneFrom !== nodeId) {
            const [g, created] = addLane(graphRef.current, laneFrom, nodeId);
            if (created) {
              graphRef.current = g;
              setHist((h) => commit(h, g));
              setSelection({ kind: "lane", id: created });
            } else toast.info(`${laneFrom} and ${nodeId} are already connected`);
          }
          setLaneFrom(nodeId); // keep drawing from the node just reached
          return;
        }
        if (nodeId) setSelection({ kind: "node", id: nodeId });
        else if (laneId) setSelection({ kind: "lane", id: laneId });
        else if (tool === "node") {
          const [g, created] = addNode(graphRef.current, x, y, nodeType);
          graphRef.current = g;
          setHist((h) => commit(h, g));
          setSelection({ kind: "node", id: created });
        } else setSelection(null);
      },
    }),
    [selection, laneFrom, tool, nodeType],
  );

  return {
    graph,
    baseVersion,
    dirty: saved === null ? (graph.nodes?.length ?? 0) > 0 || baseVersion > 0 : saved !== graph,
    tool,
    setTool: (t) => {
      setTool(t);
      setLaneFrom(null);
    },
    nodeType,
    setNodeType,
    selection,
    select: setSelection,
    laneFrom,
    edit,
    suggest,
    suggesting,
    canUndo: hist.past.length > 0,
    canRedo: hist.future.length > 0,
    undo: doUndo,
    redo: doRedo,
    local: localIssues(graph),
    server,
    saving,
    save,
    publish,
    load,
    startNew,
    versions,
    mapHooks,
  };
}
