// Laptop screens (1280x720): every screen fits (no horizontal overflow of the page) and STOP ALL stays fully visible.
import { expect, test } from "@playwright/test";

import { mockBackend, prepare } from "./mockBackend";

const SCREENS = ["fleet", "agv", "drive", "map", "missions", "tuning", "diagnostics", "replay", "settings"] as const;

test.use({ viewport: { width: 1280, height: 720 } });

for (const screen of SCREENS) {
  test(`fits a 1280x720 laptop: ${screen}`, async ({ page }) => {
    await mockBackend(page);
    await prepare(page, "dark", screen);
    await page.goto("/?splash=0");
    await page.locator("main#main").waitFor();
    await page.waitForTimeout(800);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(0);
    const box = await page.getByTestId("stop-all").boundingBox();
    expect(box).not.toBeNull();
    expect((box?.x ?? 0) + (box?.width ?? 0)).toBeLessThanOrEqual(1280);
    // the sidebar is the icon rail on a laptop-size window
    expect(await page.locator("nav[aria-label=Screens]").evaluate((n) => n.getBoundingClientRect().width)).toBeLessThan(80);
  });
}
