// Design review captures (not a regression test): full screenshots of every screen in both themes against the mocked
// backend, canvases included (3D views real), written to test-results/review/. Run on demand:
//   npx playwright test e2e/review.spec.ts
import { test } from "@playwright/test";

import { mockBackend, prepare } from "./mockBackend";

const SCREENS = ["fleet", "agv", "drive", "map", "missions", "tuning", "diagnostics", "replay", "settings", "showcase"] as const;

test.skip(!process.env.FCS_REVIEW, "set FCS_REVIEW=1 to capture design review screenshots");

// FCS_REVIEW_SIZE=1366x768 captures at a laptop size (files get the size as a suffix).
const SIZE = process.env.FCS_REVIEW_SIZE;
const SUFFIX = SIZE ? `-${SIZE}` : "";
if (SIZE) {
  const [w, h] = SIZE.split("x").map(Number);
  test.use({ viewport: { width: w ?? 1366, height: h ?? 768 } });
}

for (const theme of ["dark", "light"] as const) {
  for (const screen of SCREENS) {
    test(`review ${screen} ${theme}`, async ({ page }) => {
      await mockBackend(page, { critical: false });
      await prepare(page, theme, screen);
      await page.goto("/?splash=0");
      await page.locator("main#main").waitFor();
      if (screen === "agv" || screen === "tuning" || screen === "diagnostics") await page.getByRole("button", { name: /AGV-02/ }).first().click().catch(() => undefined);
      if (screen === "fleet") await page.getByTestId("agv-card-1").click();
      await page.waitForTimeout(2500);
      await page.screenshot({ path: `test-results/review/${screen}-${theme}${SUFFIX}.png`, fullPage: false });
    });
  }
  test(`review fleet3d ${theme}`, async ({ page }) => {
    await mockBackend(page, { critical: false });
    await prepare(page, theme, "fleet");
    await page.goto("/?splash=0");
    await page.locator("[data-testid=view-3d]").click();
    await page.waitForTimeout(5000);
    await page.screenshot({ path: `test-results/review/fleet3d-${theme}${SUFFIX}.png` });
  });
  test(`review fleet3d synthetic ${theme}`, async ({ page }) => {
    await mockBackend(page, { critical: false, noMap: true });
    await prepare(page, theme, "fleet");
    await page.goto("/?splash=0");
    await page.locator("[data-testid=view-3d]").click();
    await page.waitForTimeout(5000);
    await page.screenshot({ path: `test-results/review/fleet3d-synthetic-${theme}${SUFFIX}.png` });
  });
  test(`review fleet2d synthetic ${theme}`, async ({ page }) => {
    await mockBackend(page, { critical: false, noMap: true });
    await prepare(page, theme, "fleet");
    await page.goto("/?splash=0");
    await page.waitForTimeout(2500);
    await page.screenshot({ path: `test-results/review/fleet2d-synthetic-${theme}${SUFFIX}.png` });
  });
  test(`review cockpit3d ${theme}`, async ({ page }) => {
    await mockBackend(page, { critical: false });
    await prepare(page, theme, "drive");
    await page.goto("/?splash=0");
    await page.getByLabel("AGV to drive").selectOption({ label: "AGV-01" });
    await page.getByRole("button", { name: "3D", exact: true }).click();
    await page.waitForTimeout(5000);
    await page.screenshot({ path: `test-results/review/cockpit3d-${theme}${SUFFIX}.png` });
  });
}
