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

test("gallery and critical partial status visual regression", async ({page})=>{
  await page.goto("/ui#source=provider&key=trial-12&view=overview&namespace=provider1");
  await expect(page.locator("[data-semantic-model]")).toHaveCount(18);
  await expect(page.locator("#ui-freshness")).toHaveText("Some sources unavailable");
  await page.locator("#ui-source-filter").selectOption({label:"Provider 2"});
  await page.evaluate(()=>document.fonts.ready);
  await expect(page).toHaveScreenshot("gallery-desktop.png",{animations:"disabled",threshold:0.18,maxDiffPixelRatio:0.025});
});
test("archive Ask mobile visual regression", async ({page})=>{
  await page.setViewportSize({width:390,height:844});
  await page.goto("/ui#source=archive&key=fixture-archive&view=overview");
  await expect(page.getByRole("heading",{name:"Archived calibration review",exact:true})).toBeVisible();
  const tools=page.getByText("Run tools",{exact:true});
  const ask=page.getByRole("button",{name:"Ask archive",exact:true});
  if(!await ask.isVisible()) await tools.click();
  await ask.click();
  const dialog=page.getByRole("dialog",{name:"Ask archive"});
  await expect(dialog.getByLabel("Question")).toBeVisible();
  await page.evaluate(()=>document.fonts.ready);
  await expect(dialog).toHaveScreenshot("archive-ask-mobile.png",{animations:"disabled",threshold:0.18,maxDiffPixelRatio:0.025});
});
test("system storage dialog visual regression before any mutation",async({page})=>{
  await page.goto("/ui");
  await page.getByRole("button",{name:"System",exact:true}).click();
  const dialog=page.getByRole("dialog",{name:"System and storage"});
  await expect(dialog.getByText("fixture-running-worker",{exact:true})).toBeVisible();
  await expect(dialog.getByRole("button",{name:"Review deletion"})).toBeDisabled();
  await page.evaluate(()=>document.fonts.ready);
  await expect(dialog).toHaveScreenshot("system-storage.png",{animations:"disabled",threshold:0.18,maxDiffPixelRatio:0.025});
});
