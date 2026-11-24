// Pure helpers of the Map Studio screen (unit-tested in mapStudioLogic.test.ts).
import type { GoalBody, PublishOut } from "../api/types";

export const ID_PATTERN = /^[A-Za-z0-9_-]{1,32}$/;
export const RESOLUTION_MIN_M = 0.005;
export const RESOLUTION_MAX_M = 1.0;

export interface ImportForm {
  mapId: string;
  name: string;
  resolution: string;
  originX: string;
  originY: string;
  file: { name: string; size: number } | null;
}

export const MAX_IMPORT_BYTES = 32 * 1024 * 1024;

/** Problems with the import form, empty when it can be submitted. */
export function validateImport(f: ImportForm): string[] {
  const errors: string[] = [];
  if (!ID_PATTERN.test(f.mapId)) errors.push("Map id: 1–32 letters, digits, _ or -");
  const res = Number(f.resolution);
  if (!Number.isFinite(res) || res < RESOLUTION_MIN_M || res > RESOLUTION_MAX_M) {
    errors.push(`Resolution must be ${RESOLUTION_MIN_M}–${RESOLUTION_MAX_M} m/pixel`);
  }
  if (!Number.isFinite(Number(f.originX)) || !Number.isFinite(Number(f.originY)) || f.originX.trim() === "" || f.originY.trim() === "") {
    errors.push("Origin x and y must be numbers (metres)");
  }
  if (!f.file) errors.push("Choose an image file (PNG or PGM from map_saver)");
  else if (f.file.size > MAX_IMPORT_BYTES) errors.push("Image is larger than 32 MB");
  return errors;
}

export interface Goal {
  x: number;
  y: number;
  theta: number | null;
  nodeId: string | null;
}

/** Request body for POST /agvs/{id}/goal: a route-graph node if one was picked, else a map pose. */
export function goalBody(g: Goal): GoalBody {
  if (g.nodeId) return { node_id: g.nodeId };
  return { x: g.x, y: g.y, theta: g.theta ?? 0 };
}

export function describeGoal(g: Goal): string {
  if (g.nodeId) return `node ${g.nodeId}`;
  const heading = g.theta == null ? "any heading" : `${Math.round((g.theta * 180) / Math.PI)}°`;
  return `(${g.x.toFixed(2)}, ${g.y.toFixed(2)}) m, ${heading}`;
}

/** One line per AGV for the publish result list, failures first. */
export function summarizePublish(out: PublishOut, nameOf: (id: number) => string): { agvId: number; ok: boolean; text: string }[] {
  return Object.entries(out.results)
    .map(([id, r]) => {
      const agvId = Number(id);
      const activated = r.activated === true ? ", active" : "";
      return { agvId, ok: r.ok, text: r.ok ? `${nameOf(agvId)}: v${out.version} stored${activated}` : `${nameOf(agvId)}: ${r.message}` };
    })
    .sort((a, b) => Number(a.ok) - Number(b.ok) || a.agvId - b.agvId);
}

/** Base64 payload of a file (without the data: URL prefix). */
export function readFileBase64(file: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(reader.error ?? new Error("could not read the file"));
    reader.onload = () => {
      const url = typeof reader.result === "string" ? reader.result : "";
      resolve(url.slice(url.indexOf(",") + 1));
    };
    reader.readAsDataURL(file);
  });
}
