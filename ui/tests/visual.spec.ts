import { test, expect } from "@playwright/test";

const primary = "/ui#source=provider&key=heldout-trial&view=overview";
for (const viewport of [
  { width: 1440, height: 900 },
  { width: 1024, height: 768 },
  { width: 768, height: 1024 },
  { width: 390, height: 844 },
  { width: 320, height: 844 },
]) {
  test(`deterministic outcome view visual regression at ${viewport.width}px`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await page.goto(primary);
    await expect(page.getByRole("heading", { name: "Transit arrival prediction: held-out comparison", exact: true })).toBeVisible();
    await expect(page.locator("#ui-content")).toContainText("1.25");
    await expect(page.locator("#ui-freshness")).toHaveText("Some sources unavailable");
    await expect(page.locator("#ui-meta")).toContainText("Last recorded");
    if (viewport.width > 900) {
      await expect(page.locator("#ui-source-filter option")).not.toHaveCount(1);
      const primaryOption = page.locator("#ui-source-filter option").filter({hasText: /^Primary provider$/});
      await expect(primaryOption).toHaveCount(1);
      await page.locator("#ui-source-filter").selectOption({label:"Primary provider"});
    }
    await page.evaluate(() => document.fonts.ready);
    await expect(page).toHaveScreenshot(`outcome-${viewport.width}.png`, {
      animations: "disabled",
      threshold: 0.18,
      maxDiffPixelRatio: 0.025,
    });
  });
}
