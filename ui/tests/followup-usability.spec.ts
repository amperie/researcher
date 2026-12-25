/** Repeatable scripted UX review on a rendered disposable fixture. */
import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import {performance} from "node:perf_hooks";

const route="/ui#source=provider&key=heldout-trial&view=overview";
async function ready(page:Page){
  await expect(page.locator("#ui-main")).toHaveAttribute("aria-busy","false");
  await expect(page.locator("#ui-freshness")).not.toHaveText("Loading sources…");
}
async function audit(page:Page){
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  const result=await new AxeBuilder({page}).withTags(["wcag2a","wcag2aa","wcag21a","wcag21aa"]).analyze();
  expect(result.violations.map(v=>({id:v.id,targets:v.nodes.map(n=>n.target)}))).toEqual([]);
}
test("UX: compare a result, inspect evidence using keyboard, find a blocked run and explain its state",async({page},info)=>{
  const errors:string[]=[];page.on("pageerror",e=>errors.push(e.message));
  await page.goto(route);await ready(page);
  const metric=page.locator('[data-semantic-model="metric_comparison"]');
  await expect(metric).toContainText("1.25 minutes");
  await expect(metric).toContainText("4.00 minutes");
  await expect(metric).toContainText("Lower is better");
  await expect(page.locator("#ui-content")).toContainText("not evidence of deployment performance");
  await audit(page);
  await page.screenshot({path:info.outputPath("desktop-overview.png")});
  const evidence=metric.getByRole("button",{name:"Held-out arrival errors",exact:true});
  const evidenceStart=performance.now();
  await evidence.focus();await page.keyboard.press("Enter");
  const dialog=page.getByRole("dialog");
  await expect(dialog.getByRole("button",{name:"Download JSON",exact:true})).toBeEnabled();
  const evidenceMs=Math.round(performance.now()-evidenceStart);
  await audit(page);
  await page.screenshot({path:info.outputPath("desktop-evidence.png")});
  await page.keyboard.press("Escape");await expect(evidence).toBeFocused();
  const t=performance.now();
  await page.getByRole("searchbox",{name:"Find a run"}).fill("Offline dependent assessment");
  await page.locator("#ui-run-list").getByRole("link",{name:/Offline dependent assessment/i}).first().click();
  await ready(page);
  await expect(page.locator("#ui-meta")).toContainText("blocked");
  await expect(page.locator("#ui-content")).toContainText(/prerequisite/i);
  const blockedMs=Math.round(performance.now()-t);
  await audit(page);
  await page.screenshot({path:info.outputPath("desktop-blocked.png")});
  expect(errors).toEqual([]);
  console.log("UX tasks",JSON.stringify({evidence:{interactions:1,ms:evidenceMs},blocked:{interactions:2,ms:blockedMs},axe:"no WCAG tagged violations"}));
});
test("UX: mobile browse, recover from empty results, select historical run and inspect workflow",async({page},info)=>{
  await page.setViewportSize({width:390,height:844});
  await page.goto(route);await ready(page);
  await page.screenshot({path:info.outputPath("mobile-overview.png")});
  await page.getByRole("button",{name:"Browse runs"}).click();
  const search=page.getByRole("searchbox",{name:"Find a run"});
  await search.fill("not-a-real-research-run-84342");
  await expect(page.getByText("No runs match these filters.",{exact:true})).toBeVisible();
  const t=performance.now();
  await search.fill("Archived calibration review");
  await page.locator("#ui-run-list").getByRole("link",{name:/Archived calibration review/i}).first().click();await ready(page);
  await expect(page.getByRole("heading",{level:1,name:/Archived calibration review/i})).toBeVisible();
  await page.getByRole("button",{name:"Workflow",exact:true}).click();await ready(page);
  await expect(page.locator('[data-semantic-model="timeline"]')).toBeVisible();
  await audit(page);
  await page.screenshot({path:info.outputPath("mobile-workflow.png")});
  console.log("UX tasks",JSON.stringify({recoverAndInspect:{interactions:3,ms:Math.round(performance.now()-t)},width:390,axe:"no WCAG tagged violations"}));
});
