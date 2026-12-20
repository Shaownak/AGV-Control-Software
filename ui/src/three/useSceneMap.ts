// What the 3D views (twin, cockpit) draw as the floor: the live map while mapping, else the stored map, else nothing.
import { useEffect, useMemo, useState } from "react";

import { useAuth } from "../api/auth";
import { useMaps } from "../api/queries";
import { useTelemetry } from "../api/telemetry";
import { emptyExtent, steppedExtent, useLiveMap, useRealFleet } from "../map/liveMap";
import { fetchOccupancy, mapExtent, type OccGrid, type Rect } from "../map/mapData";

const DEFAULT_EXTENT: Rect = [0, 0, 30, 20];

export interface SceneMap {
  grid: OccGrid | null;
  extent: Rect;
  /** The AGV whose growing SLAM map is shown, or null. */
  live: number | null;
  /** Show only what was measured: a real AGV is in the fleet, or a live map is shown. */
  measured: boolean;
}

function useOccupancy(mapId: string | null): OccGrid | null {
  const token = useAuth((s) => s.token);
  const version = useMaps().data?.find((m) => m.map_id === mapId)?.version ?? 0; // mapped again: load the new one
  const [grid, setGrid] = useState<{ id: string; grid: OccGrid | null } | null>(null);
  useEffect(() => {
    if (!mapId || !token) return;
    const ctl = new AbortController();
    fetchOccupancy(mapId, token, ctl.signal)
      .then((g) => setGrid({ id: mapId, grid: g }))
      .catch(() => {
        if (!ctl.signal.aborted) setGrid({ id: mapId, grid: null });
      });
    return () => ctl.abort();
  }, [mapId, token, version]);
  return grid?.id === mapId ? grid.grid : null;
}

/** `focus`: the AGV the empty floor is centred on while there is no map (default: the first one with a pose). */
export function useSceneMap(mapId: string | null, live: number | null, focus: number | null = null): SceneMap {
  const stored = useOccupancy(live == null ? mapId : null);
  const liveMap = useLiveMap(live);
  const measured = useRealFleet() || live != null;
  const grid = live != null ? (liveMap?.grid ?? null) : stored;
  const center = live ?? focus;
  const empty = useTelemetry((s) => {
    const p = (center != null ? s.agvs[center] : Object.values(s.agvs).find((a) => a.status?.pose))?.status?.pose;
    return (p ? emptyExtent(p.x ?? 0, p.y ?? 0) : DEFAULT_EXTENT).join(",");
  });
  const key = grid ? (live != null ? steppedExtent(mapExtent(grid.meta)) : mapExtent(grid.meta)).join(",") : measured ? empty : DEFAULT_EXTENT.join(",");
  const extent = useMemo(() => key.split(",").map(Number) as Rect, [key]); // same object while the numbers are the same
  return { grid, extent, live, measured };
}
