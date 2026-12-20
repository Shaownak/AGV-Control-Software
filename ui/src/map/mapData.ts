// Occupancy map data for the 3D view: fetch the map (meta + PNG) and turn occupied cells into a small number of
// boxes (greedy rectangle merge on a downsampled grid), so walls and racks extrude cheaply as one instanced mesh.
import { apiBase } from "../lib/config";

export interface MapInfo {
  map_id: string;
  version: number;
  resolution_m: number;
  origin: { x: number; y: number };
  width: number;
  height: number;
  occupied_thresh?: number;
  free_thresh?: number;
  /** AGV that made the map (null = imported image). */
  source_agv?: number | null;
}

export interface OccGrid {
  meta: MapInfo;
  /** Row-major, row 0 = top of the image (max y), 1 = occupied. */
  cells: Uint8Array;
  /** Same layout, 1 = scanned free floor (0 = occupied or unexplored). */
  free: Uint8Array;
  w: number;
  h: number;
  /** Cell size in metres (after downsampling). */
  cell: number;
}

/** World rectangle [x0, y0, x1, y1] in metres. */
export type Rect = [number, number, number, number];

const DEFAULT_OCCUPIED = 0.65;
const DEFAULT_FREE = 0.196; // 205 (unexplored) is not free

/** A stored map with its gray pixels (latest version unless given). */
export async function fetchMapPixels(mapId: string, token: string, signal?: AbortSignal, version?: number): Promise<{ meta: MapInfo; img: ImageData } | null> {
  const q = version ? `?version=${version}` : "";
  const headers = { Authorization: `Bearer ${token}` };
  const metaRes = await fetch(`${apiBase()}/api/v1/maps/${encodeURIComponent(mapId)}${q}`, { headers, signal });
  if (!metaRes.ok) return null;
  const meta = (await metaRes.json()) as MapInfo;
  const imgRes = await fetch(`${apiBase()}/api/v1/maps/${encodeURIComponent(mapId)}/image${q}`, { headers, signal });
  if (!imgRes.ok) return null;
  const img = await decodeGray(await imgRes.blob());
  return img && { meta, img };
}

export async function fetchOccupancy(mapId: string, token: string, signal?: AbortSignal, downsample = 2): Promise<OccGrid | null> {
  const m = await fetchMapPixels(mapId, token, signal);
  return m && occupancyFromGray(m.img.data, m.img.width, m.img.height, m.meta, downsample);
}

/** The pixels of a map image. */
export async function decodeGray(png: Blob): Promise<ImageData | null> {
  const bmp = await createImageBitmap(png);
  const canvas = document.createElement("canvas");
  canvas.width = bmp.width;
  canvas.height = bmp.height;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  ctx.drawImage(bmp, 0, 0);
  return ctx.getImageData(0, 0, bmp.width, bmp.height);
}

/** Downsample an RGBA gray image into cells: occupied if any source pixel is, free if any is free and none occupied. Pure. */
export function occupancyFromGray(rgba: Uint8ClampedArray, width: number, height: number, meta: MapInfo, downsample = 2): OccGrid {
  const thr = meta.occupied_thresh ?? DEFAULT_OCCUPIED;
  const w = Math.ceil(width / downsample);
  const h = Math.ceil(height / downsample);
  const freeThr = meta.free_thresh ?? DEFAULT_FREE;
  const cells = new Uint8Array(w * h);
  const free = new Uint8Array(w * h);
  for (let py = 0; py < height; py++) {
    for (let px = 0; px < width; px++) {
      const v = rgba[(py * width + px) * 4] ?? 255;
      const i = Math.floor(py / downsample) * w + Math.floor(px / downsample);
      const occ = (255 - v) / 255;
      if (occ >= thr) cells[i] = 1;
      else if (occ < freeThr) free[i] = 1;
    }
  }
  for (let i = 0; i < free.length; i++) if (cells[i]) free[i] = 0;
  return { meta, cells, free, w, h, cell: meta.resolution_m * downsample };
}

/** Greedy merge of occupied cells into rectangles (world metres). Pure, tested. */
export function mergeRects(g: Pick<OccGrid, "cells" | "w" | "h" | "cell" | "meta">): Rect[] {
  const used = new Uint8Array(g.cells.length);
  const rects: Rect[] = [];
  const occ = (x: number, y: number) => g.cells[y * g.w + x] === 1 && used[y * g.w + x] === 0;
  for (let y = 0; y < g.h; y++) {
    for (let x = 0; x < g.w; x++) {
      if (!occ(x, y)) continue;
      let x1 = x;
      while (x1 + 1 < g.w && occ(x1 + 1, y)) x1++;
      let y1 = y;
      outer: while (y1 + 1 < g.h) {
        for (let xi = x; xi <= x1; xi++) if (!occ(xi, y1 + 1)) break outer;
        y1++;
      }
      for (let yy = y; yy <= y1; yy++) for (let xx = x; xx <= x1; xx++) used[yy * g.w + xx] = 1;
      // Image rows run from the top (max y) down.
      const ox = g.meta.origin.x;
      const top = g.meta.origin.y + g.meta.height * g.meta.resolution_m;
      rects.push([ox + x * g.cell, top - (y1 + 1) * g.cell, ox + (x1 + 1) * g.cell, top - y * g.cell]);
    }
  }
  return rects;
}

export function mapExtent(meta: MapInfo): Rect {
  return [meta.origin.x, meta.origin.y, meta.origin.x + meta.width * meta.resolution_m, meta.origin.y + meta.height * meta.resolution_m];
}
