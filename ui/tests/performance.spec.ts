/** Repeatable local timing audit; intentionally separates actual backend
 * fixture requests from synthetic browser-only scale. No live research. */
import { test, expect, type Page } from "@playwright/test";
import { performance } from "node:perf_hooks";

const native="/ui#source=provider&key=heldout-trial&view=overview";
const title="Transit arrival prediction: held-out comparison";
const ready=async(page:Page)=>{
  await expect(page.locator("#ui-main")).toHaveAttribute("aria-busy","false");
  await expect(page.locator("#ui-freshness")).not.toHaveText("Loading sources…");
};
async function timed(fn:()=>Promise<unknown>){const t=performance.now();await fn();return Math.round(performance.now()-t);}
function summary(values:number[]){
  const sorted=[...values].sort((a,b)=>a-b);
  return {samples:values,median:sorted[Math.floor(sorted.length/2)],p95:sorted[Math.ceil(sorted.length*.95)-1],max:sorted.at(-1)};
}

test("actual fixture: cold selected overview, view navigation, artifact dialog and library search latency",async({browser},testInfo)=>{
  test.setTimeout(90_000);
  const cold:number[]=[],tabs:number[]=[],artifacts:number[]=[],search:number[]=[];
  for(let i=0;i<3;i++){
    const context=await browser.newContext({viewport:{width:1440,height:900}});
    const page=await context.newPage();
    try{
      cold.push(await timed(async()=>{await page.goto(native);await expect(page.getByRole("heading",{level:1,name:title})).toBeVisible();await ready(page);await expect(page.locator('[data-semantic-model="metric_comparison"]')).toBeVisible();}));
      for(const label of ["Workflow","Overview"]){
        tabs.push(await timed(async()=>{await page.getByRole("button",{name:label,exact:true}).click();await ready(page);await expect(page.locator('[data-semantic-model]').first()).toBeVisible();}));
      }
      artifacts.push(await timed(async()=>{await page.getByRole("button",{name:"Held-out arrival errors",exact:true}).first().click();await expect(page.getByRole("dialog")).toBeVisible();await expect(page.getByRole("dialog").getByText(/Held-out arrival errors/i).first()).toBeVisible();await expect(page.getByRole("dialog").getByRole("button",{name:"Download JSON",exact:true})).toBeEnabled();}));
      await page.keyboard.press("Escape");
      search.push(await timed(async()=>{await page.getByRole("searchbox",{name:"Find a run"}).fill("Batch observation 080");await expect(page.locator("#ui-run-list a[data-row-id]")).toHaveCount(1);}));
    }finally{await context.close();}
  }
  const result={cold:summary(cold),tab:summary(tabs),artifact:summary(artifacts),search:summary(search)};
  console.log("PERF actual fixture milliseconds",JSON.stringify(result));
  await testInfo.attach("actual-fixture-timing",{body:JSON.stringify(result,null,2),contentType:"application/json"});
  // Conservative smoke budgets, not SLA claims. Detailed timings are recorded
  // separately; this catches timeouts and multi-second search regressions.
  expect(Math.max(...cold)).toBeLessThan(15000);
  expect(Math.max(...tabs,...artifacts)).toBeLessThan(10000);
  expect(Math.max(...search)).toBeLessThan(2000);
});

test("browser stress: 5,000 additional listing rows, bounded DOM and search/expansion latency",async({page},testInfo)=>{
  test.setTimeout(90_000);
  const extra=Array.from({length:5000},(_,i)=>{
    const key="benchmark-"+String(i).padStart(5,"0");
    return {id:"scope-"+key,source:"provider",namespace:"provider5",key,profile:"",legacy_id:"provider5~"+key,
      title:"Synthetic large library "+key,kind:"Study",status:"recorded",last:"2025-12-01T00:00:00Z",
      legacy:{id:"provider5~"+key,profile:"Benchmark fixture",count:1,display_fields:{sample:i}},trials:[]};
  });
  await page.route("**/api/presentation/v1/resources?*",async route=>{
    const actual=await route.fetch();
    const url=new URL(route.request().url());
    if(url.searchParams.get("source")==="workspace"&&url.searchParams.get("live")!=="true"){
      const data=await actual.json();data.runs.push(...extra);
      await route.fulfill({response:actual,json:data});
    }else await route.fulfill({response:actual});
  });
  await page.addInitScript(()=>{
    (window as any).__auditLongTasks=[];
    if(PerformanceObserver.supportedEntryTypes.includes("longtask")){
      new PerformanceObserver(list=>{for(const entry of list.getEntries())(window as any).__auditLongTasks.push(entry.duration);}).observe({entryTypes:["longtask"]});
    }
  });
  const initial=await timed(async()=>{await page.goto(native);await ready(page);await expect(page.locator("#ui-library-status")).toContainText(/5[0-9]{3} runs/);});
  await page.getByRole("button",{name:"All runs",exact:true}).click();
  const rows=page.locator("#ui-run-list a[data-row-id]");
  expect(await rows.count()).toBeLessThanOrEqual(81);
  const filters:number[]=[],expands:number[]=[];
  for(const query of ["benchmark-04999","benchmark-01234","benchmark-00000","nothing-matches-audit","benchmark-02500"]){
    filters.push(await timed(async()=>{await page.getByRole("searchbox",{name:"Find a run"}).fill(query);await expect(rows).toHaveCount(query.startsWith("nothing")?0:1);}));
  }
  await page.getByRole("searchbox",{name:"Find a run"}).clear();
  for(let i=0;i<3;i++){
    expands.push(await timed(async()=>{await page.getByRole("button",{name:"Show more runs",exact:true}).click();await expect.poll(()=>rows.count()).toBeGreaterThanOrEqual(160+i*80);}));
  }
  const browserStats=await page.evaluate(()=>({longTasks:(window as any).__auditLongTasks as number[],domNodes:document.querySelectorAll("*").length,overflow:document.documentElement.scrollWidth>innerWidth}));
  const result={addedRows:extra.length,initial,search:summary(filters),expand:summary(expands),renderedRows:await rows.count(),...browserStats};
  console.log("PERF 5000 additional synthetic rows milliseconds",JSON.stringify(result));
  await testInfo.attach("scaled-browser-timing",{body:JSON.stringify(result,null,2),contentType:"application/json"});
  expect(initial).toBeLessThan(20000);
  expect(Math.max(...filters,...expands)).toBeLessThan(3000);
  expect(result.renderedRows).toBeLessThanOrEqual(321);
  expect(browserStats.overflow).toBe(false);
});
