// Visual regression: every main screen in both themes against the mocked backend (e2e/mockBackend.ts).
// Baselines live in e2e/visual.spec.ts-snapshots; update with `npm run e2e -- --update-snapshots` after an intended
// change. Canvases (2D map, 3D views) are masked: they are covered by their own tests and vary with the GPU.
import { expect, test } from "@playwright/test";

import { mockBackend, prepare } from "./mockBackend";

const SCREENS = ["fleet", "agv", "drive", "map", "missions", "tuning", "diagnostics", "replay", "settings"] as const;

for (const theme of ["dark", "light"] as const) {
  test.describe(`${theme} theme`, () => {
    for (const screen of SCREENS) {
      test(`${screen}`, async ({ page }) => {
        await mockBackend(page);
        await prepare(page, theme, screen);
        await page.goto("/?splash=0");
        await page.locator("main#main").waitFor();
        if (screen === "agv" || screen === "tuning" || screen === "diagnostics") {
          await page.getByRole("button", { name: /AGV-02/ }).first().click().catch(() => undefined);
        }
        await page.waitForTimeout(1500);
        await expect(page).toHaveScreenshot(`${screen}-${theme}.png`, {
          animations: "disabled",
          mask: [page.locator("canvas"), page.locator("[data-testid=connection-pill]"), page.locator("input[type=datetime-local]")],
          maxDiffPixelRatio: 0.02,
        });
      });
    }

    test("login", async ({ page }) => {
      await mockBackend(page);
      await page.addInitScript((t) => localStorage.setItem("fcs-ui", JSON.stringify({ state: { theme: t }, version: 0 })), theme);
      await page.goto("/?splash=0");
      await page.getByRole("button", { name: "Sign in" }).waitFor();
      await expect(page).toHaveScreenshot(`login-${theme}.png`, { animations: "disabled", maxDiffPixelRatio: 0.02 });
    });
  });
}
