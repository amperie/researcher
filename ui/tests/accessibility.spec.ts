import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const primary = "/ui#source=provider&key=heldout-trial&view=overview";
const gallery = "/ui#source=provider&key=trial-12&view=overview&namespace=provider1";

for (const viewport of [
  { width: 1440, height: 900 },
  { width: 1024, height: 768 },
  { width: 768, height: 1024 },
  { width: 390, height: 844 },
  { width: 320, height: 844 },
]) {
  test(`scope-linked outcome stays usable at ${viewport.width}px`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await page.goto(primary);
    await expect(page.getByRole("heading", { name: "Transit arrival prediction: held-out comparison", exact: true })).toBeVisible();
    await expect(page.locator("#ui-content")).toContainText("1.25");
    await expect(page.locator("#ui-content")).toContainText("4");
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    expect(overflow).toBe(false);
    const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
    expect(result.violations.map(v => ({ id: v.id, impact: v.impact, nodes: v.nodes.map(n => n.target) }))).toEqual([]);
    const hierarchy = await new AxeBuilder({page}).withRules(["heading-order"]).analyze();
    expect(hierarchy.violations).toEqual([]);
    if (viewport.width > 900) await expect(page.locator("#ui-filters > summary")).toBeInViewport({ratio:1});
    if (viewport.width <= 900) {
      await page.getByRole("button", { name: "Browse runs" }).click();
      await expect(page.getByRole("heading", { name: "Runs", exact: true })).toBeVisible();
      const browse = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
      expect(browse.violations.map(v => ({ id: v.id, impact: v.impact, nodes: v.nodes.map(n => n.target) }))).toEqual([]);
      const browseOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
      expect(browseOverflow).toBe(false);
    }
  });
}
test("all model types are accessible in the real browser, with keyboard Evidence dialog recovery", async ({ page }) => {
  await page.goto(gallery);
  await expect(page.locator("[data-semantic-model]")).toHaveCount(18);
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(result.violations.map(v => ({ id: v.id, impact: v.impact, nodes: v.nodes.map(n => n.target) }))).toEqual([]);
  const open = page.getByRole("button", { name: "Open Held-out predictions", exact: true });
  await open.focus();
  await expect(open).toBeFocused();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  const modal = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(modal.violations.map(v => ({ id: v.id, impact: v.impact, nodes: v.nodes.map(n => n.target) }))).toEqual([]);
  await page.keyboard.press("Escape");
  await expect(dialog).not.toBeVisible();
  await expect(open).toBeFocused();
});
