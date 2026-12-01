// Dev helper: full-resolution screenshots of the running app (live backend + fake_agv), signed in with the
// isolated live-test account from live.fixture.json. Usage: node e2e/peek.mjs <outDir> [screen] [theme]
import { chromium } from "@playwright/test";
import { readFileSync } from "node:fs";

const [out = ".", screen = "fleet3d", theme = "dark"] = process.argv.slice(2);
const fx = JSON.parse(readFileSync(new URL("./live.fixture.json", import.meta.url), "utf8"));
const browser = await chromium.launch({ args: ["--use-angle=d3d11", "--enable-gpu", "--ignore-gpu-blocklist"] });
const page = await browser.newPage({ viewport: { width: 1600, height: 960 }, deviceScaleFactor: 1 });
await page.goto("http://127.0.0.1:1420/?splash=0");
await page.evaluate(([t]) => {
  localStorage.setItem("fcs-ui", JSON.stringify({ state: { theme: t, screen: "fleet", showPaths: true, showScan: false, showDetections: true, drawerOpen: true }, version: 0 }));
}, [theme]);
const r = await page.request.post("http://127.0.0.1:8470/api/v1/auth/login", { data: { username: fx.username, password: fx.password } });
const tok = await r.json();
await page.evaluate((t) => sessionStorage.setItem("fcs-auth", JSON.stringify({ state: { token: t.access_token, user: t.user }, version: 0 })), tok);
await page.goto("http://127.0.0.1:1420/?splash=0");
await page.waitForTimeout(2500);
if (screen === "fleet3d" || screen === "agv3d") {
  await page.click("[data-testid=view-3d]");
  await page.waitForTimeout(4000);
  if (screen === "agv3d") {
    await page.click("[data-testid=agv-card-1]");
    await page.waitForTimeout(2500);
  }
}
if (["agv", "drive", "map", "missions", "tuning", "diagnostics", "replay", "settings", "showcase"].includes(screen)) {
  await page.click("[data-testid=agv-card-2]").catch(() => undefined);
  await page.click(`[data-testid=nav-${screen}]`);
  await page.waitForTimeout(3500);
  const tab = process.argv[5];
  const button = process.argv[6];
  if (tab) {
    await page.getByRole("tab", { name: tab }).click();
    await page.waitForTimeout(3000);
  }
  if (button) {
    await page.getByRole("button", { name: button }).first().click();
    await page.waitForTimeout(2000);
  }
}
await page.screenshot({ path: `${out}/${screen}-${theme}${process.argv[5] ? '-' + process.argv[5] : ''}.png` });
await browser.close();
console.log("saved");
