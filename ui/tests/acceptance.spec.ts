/** Stage 4/6: realistic, disposable research task and lifecycle matrix. */
import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

async function choose(page: Page, title: string) {
  const search=page.getByRole("searchbox",{name:"Find a run"});
  await search.fill(title);
  const row=page.locator("#ui-run-list").getByRole("link",{name:new RegExp(title,"i")});
  await expect(row).toBeVisible();
  await row.click();
  await expect(page.getByRole("heading",{level:1,name:new RegExp(title,"i")})).toBeVisible();
  await expect(page.locator("#ui-main")).toHaveAttribute("aria-busy","false");
}

test("explain the held-out comparison from measured values, protocol and limitations; then trace source evidence",async ({page})=>{
  await page.goto("/ui#source=provider&key=heldout-trial&view=overview");
  await expect(page.getByRole("heading",{name:"Transit arrival prediction: held-out comparison"})).toBeVisible();
  const metric=page.locator('[data-semantic-model="metric_comparison"]');
  await expect(metric.getByText("1.25 minutes",{exact:true})).toBeVisible();
  await expect(metric.getByText("4.00 minutes",{exact:true})).toBeVisible();
  await expect(metric).toContainText("Difference: -2.75 minutes");
  await expect(metric).toContainText("Lower is better");
  await expect(metric).toContainText("Same four held-out observations");
  await expect(page.locator("#ui-content")).toContainText("not evidence of deployment performance");
  const trigger=metric.getByRole("button",{name:"Held-out arrival errors",exact:true});
  await trigger.click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.getByRole("dialog").getByText(/Held-out arrival errors/i).first()).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();
});

test("real queue lifecycle and prerequisite states stay distinct from successful scientific results",async ({page})=>{
  await page.goto("/ui");
  await expect(page.locator("#ui-freshness")).not.toHaveText("Loading sources…");
  for(const [title,status,reason] of [
    ["Offline prerequisite","cancelled","cancelled"],
    ["Offline dependent assessment","blocked","prerequisite"],
    ["Synthetic queued assessment","queued","Waiting for an available worker"],
    ["Synthetic running assessment","running","Running on fixture-machine"],
    ["Synthetic failed assessment","failed","Synthetic evaluation refused incomplete input"],
    ["Synthetic completed assessment","succeeded","Stage completed"],
  ]){
    await choose(page,title!);
    await expect(page.locator("#ui-meta")).toContainText(status!);
    await expect(page.locator("#ui-content")).toContainText(new RegExp(reason!,"i"));
    await page.getByRole("button",{name:"Workflow",exact:true}).click();
    await expect(page.locator("#ui-main")).toHaveAttribute("aria-busy","false");
    await expect(page.locator('[data-semantic-model="timeline"]')).toBeVisible();
  }
  await page.getByRole("combobox",{name:"Status",exact:true}).selectOption("attention");
  await page.getByRole("searchbox",{name:"Find a run"}).clear();
  await expect(page.locator("#ui-run-list").getByRole("link",{name:/Offline dependent assessment/i})).toBeVisible();
  await expect(page.locator("#ui-run-list").getByRole("link",{name:/Synthetic running assessment/i})).toHaveCount(0);
});

test("bounded listing pagination keeps exact identities; search a long mixed run list and recover from no matches",async ({page,request})=>{
  const ids=new Set<string>();let cursor:string|undefined;let batches=0;
  do {
    const response=await request.get("/api/presentation/v1/resources",{params:{source:"workspace",limit:17,...(cursor?{cursor}:{})}});
    expect(response.ok()).toBeTruthy();
    const data=await response.json();
    expect(data.runs.length).toBeLessThanOrEqual(17);
    for(const row of data.runs) {expect(ids.has(row.id)).toBe(false);ids.add(row.id);}
    cursor=data.next_cursor||undefined;
    batches++;
    expect(batches).toBeLessThan(20);
  }while(cursor);
  expect(ids.size).toBeGreaterThan(80);
  await page.goto("/ui");
  await expect(page.locator("#ui-freshness")).not.toHaveText("Loading sources…");
  const search=page.getByRole("searchbox",{name:"Find a run"});
  await search.fill("zz nonexistent research run");
  await expect(page.locator("#ui-run-list").getByRole("link")).toHaveCount(0);
  await search.clear();
  await choose(page,"Batch observation 080");
  await expect(page.locator("#ui-content")).toContainText("2 / 3");
  expect(new URL(page.url()).hash).toContain("key=batch-080");
});

test("empty history stays explicitly empty and is accessible at 200% reflow width",async ({page})=>{
  await page.setViewportSize({width:720,height:450}); // reflow equivalent to 1440x900 at 200% layout zoom
  await page.goto("/ui#source=provider&key=trial-12&view=overview&namespace=provider6");
  await expect(page.getByRole("heading",{name:"Synthetic empty evidence"})).toBeVisible();
  await expect(page.locator("#ui-content")).toContainText("No saved stages were recorded");
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy();
  const axe=await new AxeBuilder({page}).withTags(["wcag2a","wcag2aa","wcag21a","wcag21aa"]).analyze();
  expect(axe.violations.map(v=>({id:v.id,nodes:v.nodes.map(n=>n.target)}))).toEqual([]);
});

test("desktop exact link keeps library search visible while revealing a far-down selection", async ({page})=>{
  await page.setViewportSize({width:1440,height:900});
  await page.goto("/ui#source=provider&key=batch-080&view=overview&namespace=provider5");
  await expect(page.getByRole("heading",{name:"Batch observation 080",exact:true})).toBeVisible();
  await expect(page.locator("#ui-freshness")).not.toHaveText("Loading sources…");
  const search=page.getByRole("searchbox",{name:"Find a run"});
  const bounds=await search.boundingBox();
  expect(bounds).not.toBeNull();
  expect(bounds!.y).toBeGreaterThanOrEqual(58);
  expect(bounds!.y+bounds!.height).toBeLessThan(900);
  await expect(page.locator("#ui-run-list").getByRole("link",{name:/Batch observation 080/})).toBeInViewport();
  await search.fill("PM2.5 sensor calibration");
  await expect(page.locator("#ui-run-list").getByRole("link",{name:/PM2.5 sensor calibration/})).toBeVisible();
});
