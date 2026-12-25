import {test,expect} from "@playwright/test";

const gallery="/ui#source=provider&key=trial-12&view=overview&namespace=provider1";
test("actual scoped native gallery renders all eighteen model types with inert evidence",async({page})=>{
  const errors:string[]=[],writes:string[]=[];
  page.on("pageerror",e=>errors.push(String(e)));
  page.on("request",r=>{if(!["GET","HEAD","OPTIONS"].includes(r.method()))writes.push(r.url());});
  await page.goto(gallery);
  await expect(page.getByRole("heading",{name:"Synthetic semantic component gallery",exact:true})).toBeVisible();
  await expect(page.locator("[data-semantic-model]")).toHaveCount(18);
  const metric=page.locator('[data-semantic-model="metric_comparison"]');
  await expect(metric.getByText("0.117 target units",{exact:true})).toBeVisible();
  await expect(metric.getByText("0.949 target units",{exact:true})).toBeVisible();
  await expect(metric.getByText("Better against the stated objective")).toBeVisible();
  await expect(metric.getByText(/same 120 held-out samples/i)).toBeVisible();
  await expect(page.locator('[data-semantic-model="comparison_table"] table')).toBeVisible();
  await expect(page.locator('[data-semantic-model="series"] svg[role="img"]')).toBeVisible();
  await expect(page.locator('[data-semantic-model="series"] table')).toBeVisible();
  await expect(page.locator('[data-semantic-model="graph"] svg[role="img"]')).toBeVisible();
  await expect(page.locator('[data-semantic-model="graph"] table')).toBeVisible();
  await expect(page.locator('[data-semantic-model="matrix"] table')).toContainText("Not recorded");
  await expect(page.locator('[data-semantic-model="timeline"]')).toContainText("Planned or not observed");
  await expect(page.locator('[data-semantic-model="form"]')).toContainText(/not an archive|cannot authorize|not available here/i);
  await expect(page.locator('[data-semantic-model="form"] button[type="submit"]')).toBeDisabled();
  await expect(page.locator('[data-semantic-model="diagnostics"]').getByText("Run metadata")).toBeVisible();
  // The actual provider artifact resolves by host scope/ref, not a path or raw
  // handle. Clicking this explicit action opens only a read preview.
  const open=page.locator('[data-semantic-model="artifact_list"]').getByRole("button",{name:"Open Held-out predictions"});
  await open.click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).not.toBeVisible();
  expect(errors).toEqual([]);
  expect(writes).toEqual([]);
});
test("native malformed optional section preserves valid peers; root fallback preserves legacy data",async({page})=>{
  await page.goto("/ui#source=provider&key=trial-12&view=overview&namespace=provider2");
  await expect(page.getByRole("heading",{name:"Moisture calibration — malformed optional section",exact:true})).toBeVisible();
  await expect(page.locator('[data-semantic-model="metric_comparison"]')).toBeVisible();
  await expect(page.locator('[data-semantic-model="objective"]')).toHaveCount(0);
  await expect(page.getByText(/unavailable presentation section/)).toBeVisible();
  await page.goto("/ui#source=provider&key=trial-12&view=overview&namespace=provider3");
  await expect(page.getByRole("heading",{name:"Legacy fallback — incompatible presentation",exact:true})).toBeVisible();
  await expect(page.locator('[data-semantic-model="metric_comparison"]')).toContainText("2 / 3");
  await expect(page.getByText(/native presentation is unavailable/i)).toBeVisible();
});
test("narrow real gallery keeps readable metric data and local table overflow",async({page})=>{
  await page.setViewportSize({width:320,height:844});
  await page.goto(gallery);
  await expect(page.getByRole("heading",{name:"Synthetic semantic component gallery",exact:true})).toBeVisible();
  await expect(page.locator('[data-semantic-model="metric_comparison"]').getByText("0.117 target units",{exact:true})).toBeVisible();
  const wide=await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth);
  expect(wide).toBe(false);
  const table=page.locator('[data-semantic-model="comparison_table"] .semantic-table-wrap');
  await expect(table).toBeVisible();
  await table.focus();
  await expect(table).toBeFocused();
});
