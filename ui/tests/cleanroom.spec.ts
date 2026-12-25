/** Independently authored external provider, using only SDK/docs/catalog. */
import { test,expect } from "@playwright/test";
test("clean-room provider integrates without framework-specific code and keeps legacy detail",async({page,request})=>{
  const errors:string[]=[],writes:string[]=[];
  page.on("pageerror",e=>errors.push(String(e)));
  page.on("request",r=>{if(!["GET","HEAD","OPTIONS"].includes(r.method()))writes.push(r.url());});
  await page.goto("/ui");
  const search=page.getByRole("searchbox",{name:"Find a run"});
  await search.fill("PM2.5 sensor calibration");
  const row=page.locator("#ui-run-list").getByRole("link",{name:/PM2.5 sensor calibration/i});
  await row.click();
  await expect(page.getByRole("heading",{level:1,name:/PM2.5 sensor calibration/})).toBeVisible();
  const metric=page.locator('[data-semantic-model="metric_comparison"]').first();
  await expect(metric).toContainText("1.00 µg/m³");
  await expect(metric).toContainText("5.00 µg/m³");
  await expect(metric).toContainText("Same six paired held-out");
  await expect(metric).toContainText("Lower is better");
  await expect(page.locator("#ui-content")).toContainText("Six synthetic observations only");
  await expect(page.locator("#ui-content")).toContainText("Proposed");
  const actualHash=new URL(page.url()).hash;
  expect(actualHash).toContain("key=pm25-calibration-holdout");
  for(const name of ["Workflow","Evidence","Diagnostics","Overview"]){
    await page.getByRole("button",{name,exact:true}).click();
    await expect(page.locator("#ui-main")).toHaveAttribute("aria-busy","false");
    await expect(page.locator("[data-semantic-model]").first()).toBeVisible();
    await expect(page.locator("#ui-notice")).not.toContainText("Native presentation was unavailable");
  }
  await page.getByRole("button",{name:"Evidence",exact:true}).click();
  const open=page.locator("#ui-content").getByRole("button",{name:/Open Six paired PM2.5 readings/});
  await open.click();
  const modal=page.getByRole("dialog");
  await expect(modal.getByText(/Six paired PM2.5 readings/i).first()).toBeVisible();
  await modal.getByRole("button",{name:"Raw JSON",exact:true}).click();
  await expect(modal.locator("pre")).toContainText("obs-06");
  await page.keyboard.press("Escape");
  await expect(open).toBeFocused();
  const old=await page.locator("#ui-legacy").getAttribute("href");
  expect(old).toContain("run=");
  const legacyPage=await request.get(old!);
  expect(legacyPage.ok()).toBeTruthy();
  expect(errors).toEqual([]);
  expect(writes).toEqual([]);
});
