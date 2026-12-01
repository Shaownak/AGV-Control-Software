// Live run-through against fake_agv (10 AGVs with scheduled faults, see .claude/launch.json "fake-agv-10") and the
// isolated live backend: watches the UI for ~2 minutes after a fresh fake_agv start and logs what it sees: E-stop
// banner, critical alarm banner, AGV-07 going offline and coming back, faults, AGVs sharing a passing lane
// (overtaking). Screenshots at the key moments. Usage: node e2e/live-check.mjs <outDir> [seconds]
import { chromium } from "@playwright/test";
import { readFileSync } from "node:fs";

const [out = ".", secondsArg = "120"] = process.argv.slice(2);
const fx = JSON.parse(readFileSync(new URL("./live.fixture.json", import.meta.url), "utf8"));
const API = "http://127.0.0.1:8470/api/v1";
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1600, height: 960 } });
const tok = await (await page.request.post(`${API}/auth/login`, { data: { username: fx.username, password: fx.password } })).json();
await page.goto("http://127.0.0.1:1420/?splash=0");
await page.evaluate((t) => sessionStorage.setItem("fcs-auth", JSON.stringify({ state: { token: t.access_token, user: t.user }, version: 0 })), tok);
await page.evaluate(() => localStorage.setItem("fcs-ui", JSON.stringify({ state: { theme: "dark", screen: "fleet", showPaths: true, drawerOpen: true }, version: 0 })));
await page.goto("http://127.0.0.1:1420/?splash=0");
await page.locator("main#main").waitFor();

const seen = new Set();
const log = (t, what) => {
  if (seen.has(what)) return;
  seen.add(what);
  console.log(`${t.toFixed(0).padStart(4)} s  ${what}`);
};
const t0 = Date.now();
const shots = new Set();
while ((Date.now() - t0) / 1000 < Number(secondsArg)) {
  const t = (Date.now() - t0) / 1000;
  if (await page.getByTestId("estop-banner").isVisible()) log(t, "E-stop banner visible: " + (await page.getByTestId("estop-banner").innerText()).split("\n").slice(0, 3).join(" "));
  if (await page.getByTestId("critical-banner").isVisible()) log(t, "critical alarm banner visible");
  const card7 = await page.getByTestId("agv-card-7").innerText().catch(() => "");
  if (/Offline/.test(card7)) {
    log(t, "AGV-07 card shows Offline");
    if (!shots.has("offline")) {
      shots.add("offline");
      await page.screenshot({ path: `${out}/live-agv07-offline.png` });
    }
  } else if (seen.has("AGV-07 card shows Offline")) log(t, "AGV-07 back online: " + card7.split("\n").slice(0, 2).join(" "));
  for (const id of [3, 5, 9]) {
    const c = await page.getByTestId(`agv-card-${id}`).innerText().catch(() => "");
    const m = c.match(/E-stop|Fault/);
    if (m) log(t, `AGV-0${id} card: ${m[0]}`);
  }
  const agvs = await (await page.request.get(`${API}/agvs`, { headers: { Authorization: `Bearer ${tok.access_token}` } })).json();
  const byLane = new Map();
  for (const a of agvs) {
    const lane = a.status?.current_lane;
    if (a.online && lane) byLane.set(lane, [...(byLane.get(lane) ?? []), a.name]);
  }
  for (const [lane, names] of byLane) if (names.length > 1) log(t, `shared lane ${lane}: ${names.join(", ")} (passing corridor)`);
  await page.waitForTimeout(1500);
}
await page.screenshot({ path: `${out}/live-fleet-end.png` });
await page.click("[data-testid=view-3d]");
await page.waitForTimeout(4000);
await page.screenshot({ path: `${out}/live-fleet3d-end.png` });
await browser.close();
console.log("done");
