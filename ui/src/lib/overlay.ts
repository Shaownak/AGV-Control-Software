// Geometry for drawing detection boxes over a <video> shown with object-fit: contain.

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** Where the video picture actually lies inside its element (letterboxed, aspect ratio kept). */
export function containRect(elementW: number, elementH: number, videoW: number, videoH: number): Rect {
  if (elementW <= 0 || elementH <= 0 || videoW <= 0 || videoH <= 0) return { x: 0, y: 0, w: 0, h: 0 };
  const scale = Math.min(elementW / videoW, elementH / videoH);
  const w = videoW * scale;
  const h = videoH * scale;
  return { x: (elementW - w) / 2, y: (elementH - h) / 2, w, h };
}

/** Maps a detection box (pixels of an image_width x image_height frame, top-left origin) into element pixels. */
export function mapBox(
  box: { x: number; y: number; w: number; h: number },
  imageW: number,
  imageH: number,
  picture: Rect,
): Rect {
  if (imageW <= 0 || imageH <= 0) return { x: 0, y: 0, w: 0, h: 0 };
  const sx = picture.w / imageW;
  const sy = picture.h / imageH;
  return { x: picture.x + box.x * sx, y: picture.y + box.y * sy, w: box.w * sx, h: box.h * sy };
}

/** Box colour per class: people stand out (they matter for safety), everything else is neutral. */
export function boxColor(className: string): string {
  if (className === "person") return "#f43f5e";
  if (["car", "truck", "bus", "motorcycle", "bicycle", "forklift"].includes(className)) return "#f59e0b";
  return "#38bdf8";
}

/** Detections older than this are not drawn (a frozen box would be misleading). */
export const DETECTIONS_STALE_MS = 1500;
