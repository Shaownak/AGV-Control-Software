// The SLAM map of an AGV that is mapping right now, and which AGV that is. One polled query feeds every view.
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError } from "../api/client";
import { useTelemetry, type AgvLive } from "../api/telemetry";
import type { components } from "../generated/api";
import { useUi } from "../store";
import { decodeGray, occupancyFromGray, type MapInfo, type OccGrid, type Rect } from "./mapData";

type LiveMapOut = components["schemas"]["LiveMapOut"];

/** slam_toolbox updates its map every 2 s (agv_navigation slam_toolbox.yaml). */
export const LIVE_MAP_POLL_MS = 1000;
/** Larger maps are drawn at a coarser cell size so walls stay a reasonable number of boxes. */
const MAX_GRID_SIDE = 600;
const EXTENT_STEP_M = 5;
const EMPTY_HALF_M = 6;

export interface LiveMap {
  agvId: number;
  stamp: number;
  meta: MapInfo;
  /** RGBA gray pixels of the map image (row 0 = top). */
  rgba: Uint8ClampedArray<ArrayBuffer>;
  grid: OccGrid;
}

/** The AGV whose live map is shown: the selected one if it is mapping. Otherwise the first one that is mapping, unless
 * another online AGV works on a stored map (the live map has its own origin: the others would be drawn in the wrong
 * place). `always` drops that exception (Map Studio, which is about the mapping AGV). */
export function pickMappingAgv(agvs: Record<number, AgvLive>, selected: number | null, always = false): number | null {
  const online = Object.values(agvs).filter((a) => a.online);
  const mapping = online.filter((a) => a.status?.mapping).sort((a, b) => a.agv_id - b.agv_id);
  if (mapping.some((a) => a.agv_id === selected)) return selected;
  const first = mapping[0];
  if (!first) return null;
  return always || online.every((a) => a.status?.mapping || !a.status?.map_id) ? first.agv_id : null;
}

export function useMappingAgv(always = false): number | null {
  const selected = useUi((s) => s.selected);
  return useTelemetry((s) => pickMappingAgv(s.agvs, selected, always));
}

/** True when a real AGV is in the fleet: then nothing on the floor may be invented (no synthetic hall). */
export function hasRealAgv(agvs: Record<number, AgvLive>): boolean {
  return Object.values(agvs).some((a) => a.info?.simulated === false);
}

export const useRealFleet = (): boolean => useTelemetry((s) => hasRealAgv(s.agvs));

export function liveMapInfo(agvId: number, m: LiveMapOut): MapInfo {
  return {
    map_id: `live:${agvId}`,
    version: 0,
    resolution_m: m.resolution_m,
    origin: { x: m.origin.x ?? 0, y: m.origin.y ?? 0 },
    width: m.width,
    height: m.height,
    occupied_thresh: m.occupied_thresh,
    free_thresh: m.free_thresh,
  };
}

async function fetchLiveMap(agvId: number, prev: LiveMap | null, signal: AbortSignal): Promise<LiveMap | null> {
  let out: LiveMapOut | undefined;
  try {
    out = await api<LiveMapOut | undefined>(`/agvs/${agvId}/live-map${prev ? `?after=${prev.stamp}` : ""}`, { signal });
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null; // nothing received yet, or mapping just ended
    throw err;
  }
  if (!out) return prev; // 204: no newer map
  const bytes = Uint8Array.from(atob(out.image_base64), (c) => c.charCodeAt(0));
  const img = await decodeGray(new Blob([bytes], { type: "image/png" }));
  if (!img) return prev;
  const meta = liveMapInfo(agvId, out);
  const step = Math.max(1, Math.ceil(Math.max(out.width, out.height) / MAX_GRID_SIDE));
  return { agvId, stamp: out.stamp, meta, rgba: img.data, grid: occupancyFromGray(img.data, img.width, img.height, meta, step) };
}

/** The newest live map of `agvId` (null = not mapping, or no map received yet). */
export function useLiveMap(agvId: number | null): LiveMap | null {
  const qc = useQueryClient();
  const key = ["live-map", agvId];
  const q = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => fetchLiveMap(agvId ?? 0, qc.getQueryData<LiveMap | null>(key) ?? null, signal),
    enabled: agvId != null,
    refetchInterval: LIVE_MAP_POLL_MS,
    staleTime: 0,
    gcTime: 0,
    retry: false,
    structuralSharing: false,
  });
  return agvId == null ? null : (q.data ?? null);
}

/** Grown outward to whole 5 m steps: the camera follows a growing map in a few calm moves, not on every update. */
export function steppedExtent([x0, y0, x1, y1]: Rect): Rect {
  const s = EXTENT_STEP_M;
  return [Math.floor(x0 / s) * s, Math.floor(y0 / s) * s, Math.ceil(x1 / s) * s, Math.ceil(y1 / s) * s];
}

/** The empty floor shown around an AGV that has no map yet. It moves in steps, so it stands still while the AGV drives
 * but finds the AGV again when its position starts over (Pi restarted). */
export function emptyExtent(x: number, y: number): Rect {
  const cx = Math.round(x / EMPTY_HALF_M) * EMPTY_HALF_M + 0; // + 0: no negative zero
  const cy = Math.round(y / EMPTY_HALF_M) * EMPTY_HALF_M + 0;
  return [cx - EMPTY_HALF_M, cy - EMPTY_HALF_M, cx + EMPTY_HALF_M, cy + EMPTY_HALF_M];
}
