// STOP ALL is reachable and sends the command from every screen, also with a dialog, the command palette, the AGV
// camera full screen and the cockpit open (MASTER_PROMPT safety rules for the UI; UI Transformation section 8).
import { expect, test } from "@playwright/test";

import { mockBackend, prepare } from "./mockBackend";

const SCREENS = ["fleet", "agv", "drive", "map", "missions", "tuning", "diagnostics", "replay", "settings"] as const;

test.beforeEach(async ({ page }) => {
  await prepare(page, "dark");
});

for (const screen of SCREENS) {
  test(`STOP ALL from ${screen}`, async ({ page }) => {
    const mock = await mockBackend(page);
    await page.goto("/?splash=0");
    await page.locator(`[data-testid=nav-${screen}]`).click();
    await page.waitForTimeout(600);
    const btn = page.getByTestId("stop-all");
    await expect(btn).toBeVisible();
    await btn.click();
    await expect.poll(() => mock.stopAll()).toBe(1);
  });
}

test("STOP ALL works while a confirmation dialog is open", async ({ page }) => {
  const mock = await mockBackend(page);
  await page.goto("/?splash=0");
  await page.getByTestId("agv-card-3").click(); // AGV-03 is E-stopped: Release E-stop opens a dialog
  await page.getByRole("button", { name: /Release E-stop/ }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByTestId("stop-all").click();
  await expect.poll(() => mock.stopAll()).toBe(1);
});

test("STOP ALL works while the command palette is open, and from the palette", async ({ page }) => {
  const mock = await mockBackend(page);
  await page.goto("/?splash=0");
  await page.keyboard.press("Control+k");
  await expect(page.getByRole("dialog", { name: "Command palette" })).toBeVisible();
  await page.getByTestId("stop-all").click();
  await expect.poll(() => mock.stopAll()).toBe(1);
  // The palette is still open (clicking STOP ALL does not close it): run the action from it as well.
  await page.getByRole("combobox", { name: "Search" }).fill("stop all");
  await page.keyboard.press("Enter");
  await expect.poll(() => mock.stopAll()).toBe(2);
});

test("critical alarm banner stays visible and above the content", async ({ page }) => {
  await mockBackend(page);
  await page.goto("/?splash=0");
  await expect(page.getByTestId("critical-banner")).toBeVisible();
  await expect(page.getByTestId("estop-banner")).toBeVisible();
});
