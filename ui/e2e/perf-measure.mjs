// Performance numbers for progress.md: frame rate of the Fleet view (2D, 3D per quality preset, reduced motion) with
// 10 live AGVs at 10 Hz (fake_agv + live backend), and cold start to interactive of the production build.
// Usage: node e2e/perf-measure.mjs [baseUrl=http://127.0.0.1:1420] [--headed]
import { chromium } from "@playwright/test";
import { readFileSync } from "node:fs";

const base = process.argv.find((a) => a.startsWith("http")) ?? "http://127.0.0.1:1420";
const headed = process.argv.includes("--headed");
const fx = JSON.parse(readFileSync(new URL("./live.fixture.json", import.meta.url), "utf8"));
const browser = await chromium.launch({ headless: !headed, args: ["--use-angle=d3d11", "--enable-gpu", "--ignore-gpu-blocklist", "--disable-frame-rate-limit=false"] });
const ctx = await browser.newContext({ viewport: { width: 1600, height: 960 } });
const page = await ctx.newPage();
const tok = await (await page.request.post("http://127.0.0.1:8470/api/v1/auth/login", { data: { username: fx.username, password: fx.password } })).json();

async function session(prefs) {
  await page.goto(`${base}/?splash=0`);
  await page.evaluate(
    ([t, p]) => {
      sessionStorage.setItem("fcs-auth", JSON.stringify({ state: { token: t.access_token, user: t.user }, version: 0 }));
      localStorage.setItem("fcs-ui", JSON.stringify({ state: { theme: "dark", screen: "fleet", showPaths: true, drawerOpen: true }, version: 0 }));
      localStorage.setItem("fcs-prefs", JSON.stringify({ state: { accent: "graphite", reduceMotion: false, quality: "auto", detectedQuality: null, fleetView: "2d", railExpanded: false, sound: { master: 0, volume: { interface: 0, notifications: 0, alarms: 0.35 }, muted: { interface: true, notifications: true } }, ...p }, version: 1 }));
    },
    [tok, prefs],
  );
}

const measure = () =>
  page.evaluate(
    () =>
      new Promise((res) => {
        let n = 0;
        const t0 = performance.now();
        let last = t0;
        let worst = 0;
        let slow = 0;
        const f = (t) => {
          worst = Math.max(worst, t - last);
          if (t - last > 33.4) slow++;
          last = t;
          n++;
          if (t - t0 < 8000) requestAnimationFrame(f);
          else res({ fps: +(n / ((t - t0) / 1000)).toFixed(1), worstFrameMs: +worst.toFixed(1), framesOver33ms: slow });
        };
        requestAnimationFrame(f);
      }),
  );

const renderer = async () =>
  page.evaluate(() => {
    const c = document.createElement("canvas");
    const g = c.getContext("webgl2");
    const e = g?.getExtension("WEBGL_debug_renderer_info");
    return e ? g.getParameter(e.UNMASKED_RENDERER_WEBGL) : "none";
  });

const results = {};
for (const [name, prefs, view3d] of [
  ["2d", {}, false],
  ["3d-auto", { quality: "auto" }, true],
  ["3d-high", { quality: "high" }, true],
  ["3d-balanced", { quality: "balanced" }, true],
  ["3d-performance-reduced-motion", { quality: "performance", reduceMotion: true }, true],
]) {
  await session(prefs);
  await page.goto(`${base}/?splash=0`);
  await page.locator("main#main").waitFor();
  if (view3d) await page.click("[data-testid=view-3d]");
  await page.waitForTimeout(5000);
  results[name] = await measure();
  console.log(name, JSON.stringify(results[name]));
}
results.renderer = await renderer();
results.detectedQuality = await page.evaluate(() => JSON.parse(localStorage.getItem("fcs-prefs") ?? "{}").state?.detectedQuality);

// Cold start: new page, navigation start -> Fleet screen interactive (cards rendered and clickable), splash skipped
// (the splash's own minimum is a presentation choice, measured separately as the boot sequence).
const cold = [];
for (let i = 0; i < 3; i++) {
  const p = await ctx.newPage();
  await p.addInitScript((t) => sessionStorage.setItem("fcs-auth", JSON.stringify({ state: { token: t.access_token, user: t.user }, version: 0 })), tok);
  await p.goto(`${base}/?splash=0`, { waitUntil: "commit" });
  await p.locator("[data-testid=agv-card-1]").waitFor();
  cold.push(await p.evaluate(() => Math.round(performance.now())));
  await p.close();
}
results.coldStartToFleetInteractiveMs = cold;
// Boot splash with real checks (signed in): time until the shell is visible.
const s = await ctx.newPage();
await s.addInitScript((t) => sessionStorage.setItem("fcs-auth", JSON.stringify({ state: { token: t.access_token, user: t.user }, version: 0 })), tok);
await s.goto(`${base}/`, { waitUntil: "commit" });
await s.locator("[data-testid=splash]").waitFor();
await s.locator("[data-testid=splash]").waitFor({ state: "detached", timeout: 15000 });
results.bootSplashToShellMs = await s.evaluate(() => Math.round(performance.now()));
await browser.close();
console.log(JSON.stringify(results, null, 2));
