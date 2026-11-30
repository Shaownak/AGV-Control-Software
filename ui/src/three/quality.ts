// 3D quality presets (Auto / High / Balanced / Performance). Auto is detected from the GPU on first run and can be
// changed in Settings > Quality. Without WebGL the app falls back to the 2D views automatically.
import { effectiveQuality, usePrefs, type Quality } from "../prefs";

export interface QualitySettings {
  /** Device pixel ratio cap. */
  dpr: number;
  shadows: boolean;
  postprocessing: boolean;
  particles: boolean;
  antialias: boolean;
  /** Image-based lighting from code-made light panels (metal reflections). */
  envLights: boolean;
  shadowMapSize: number;
  /** Re-render the shadow map every n-th frame (AGVs move slowly; 1 = every frame). */
  shadowEvery: number;
  /** Bloom render scale (fraction of the canvas). */
  bloomScale: number;
}

export const QUALITY: Record<Quality, QualitySettings> = {
  high: { dpr: 2, shadows: true, postprocessing: true, particles: true, antialias: true, envLights: true, shadowMapSize: 2048, shadowEvery: 1, bloomScale: 1 },
  balanced: { dpr: 1.25, shadows: true, postprocessing: true, particles: false, antialias: false, envLights: true, shadowMapSize: 1024, shadowEvery: 3, bloomScale: 0.5 },
  performance: { dpr: 1, shadows: false, postprocessing: false, particles: false, antialias: false, envLights: false, shadowMapSize: 512, shadowEvery: 4, bloomScale: 0.5 },
};

let webgl: boolean | null = null;

/** Whether this machine can create a WebGL2 (or WebGL) context. Cached. */
export function webglAvailable(): boolean {
  if (webgl !== null) return webgl;
  try {
    const c = document.createElement("canvas");
    webgl = !!(c.getContext("webgl2") ?? c.getContext("webgl"));
  } catch {
    webgl = false;
  }
  return webgl;
}

/** Classify the GPU from its renderer string (WEBGL_debug_renderer_info). Pure, for tests. */
export function classifyRenderer(renderer: string): Quality {
  const r = renderer.toLowerCase();
  if (/swiftshader|llvmpipe|software|microsoft basic render/.test(r)) return "performance";
  if (/nvidia|geforce|rtx|quadro|radeon rx|radeon pro|apple m[1-9]|arc a\d/.test(r)) return "high";
  if (/intel|uhd|iris|radeon|adreno|mali|apple/.test(r)) return "balanced";
  return "balanced";
}

/** First-run GPU detection; stores the result in the prefs (used by the Auto preset). */
export function detectQuality(): Quality {
  const known = usePrefs.getState().detectedQuality;
  if (known) return known;
  let q: Quality = "performance";
  try {
    const c = document.createElement("canvas");
    const gl = (c.getContext("webgl2") ?? c.getContext("webgl"));
    if (gl) {
      const ext = gl.getExtension("WEBGL_debug_renderer_info");
      const name = ext ? String(gl.getParameter(ext.UNMASKED_RENDERER_WEBGL)) : String(gl.getParameter(gl.RENDERER));
      q = classifyRenderer(name);
      gl.getExtension("WEBGL_lose_context")?.loseContext();
    }
  } catch {
    q = "performance";
  }
  usePrefs.getState().setDetectedQuality(q);
  return q;
}

export function useQualitySettings(): { quality: Quality; settings: QualitySettings; reduced: boolean } {
  const choice = usePrefs((s) => s.quality);
  const detected = usePrefs((s) => s.detectedQuality);
  const reduced = usePrefs((s) => s.reduceMotion);
  const quality = effectiveQuality(choice, detected);
  return { quality, settings: QUALITY[quality], reduced };
}
