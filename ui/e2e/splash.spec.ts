// Boot splash: covers the whole app (the command bar must not show through it) and shows its own STOP ALL
// (the button itself is covered by stop-all.spec).
import { expect, test } from "@playwright/test";

import { mockBackend, prepare } from "./mockBackend";

test("splash covers the command bar and keeps STOP ALL", async ({ page }) => {
  await mockBackend(page, { critical: false }); // a critical alarm ends the splash at once
  await prepare(page, "light", "fleet");
  // full motion: the splash keeps its minimum reveal time (with reduced motion it may be gone before the checks)
  await page.addInitScript(() => {
    const raw = localStorage.getItem("fcs-prefs");
    if (!raw) return;
    const prefs = JSON.parse(raw) as { state: Record<string, unknown> };
    prefs.state.reduceMotion = false;
    localStorage.setItem("fcs-prefs", JSON.stringify(prefs));
  });
  await page.goto("/");
  const splash = page.getByTestId("splash");
  await splash.waitFor();
  // Stacking order, not a hit test: a critical alarm from the mocked fleet may end the splash at any moment.
  const z = await page.evaluate(() => {
    const zi = (el: Element | null) => Number(el ? getComputedStyle(el).zIndex : NaN);
    return { splash: zi(document.querySelector("[data-testid=splash]")), bar: zi(document.querySelector("header")) };
  });
  expect(z.splash).toBeGreaterThan(z.bar);
  await expect(splash.getByTestId("stop-all")).toHaveCount(1);
});
