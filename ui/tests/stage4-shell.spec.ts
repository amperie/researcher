/** Adversarial navigation and migration journeys against the disposable app. */
import { test, expect, type Page } from "@playwright/test";

const legacyTitle = "Historical weigh station observations";
const scopedLegacy = "/ui#source=provider&key=heldout-trial&view=overview&namespace=provider0";

async function loaded(page: Page) {
  await expect(page.getByRole("heading", {level:1,name:legacyTitle})).toBeVisible();
  await expect(page.locator("#ui-main")).toHaveAttribute("aria-busy","false");
}

test("keyboard skip to selected run preserves scope and outcome",async({page})=>{
  await page.goto(scopedLegacy);await loaded(page);
  const hash=new URL(page.url()).hash;
  const skip=page.getByRole("link",{name:"Skip to selected run"});
  await skip.focus();await page.keyboard.press("Enter");
  await expect(page.getByRole("heading",{level:1,name:legacyTitle})).toBeVisible();
  await expect(page.locator("#ui-main")).toBeFocused();
  expect(new URL(page.url()).hash).toBe(hash);
});

test("legacy hash waits for and recovers a failed source retry",async({page})=>{
  let fail=true;
  await page.route("**/api/presentation/v1/resources?**",async route=>{
    if(fail&&new URL(route.request().url()).searchParams.get("source")==="workspace")await route.abort("failed");
    else await route.continue();
  });
  await page.goto("/ui#run=provider0~heldout-trial&loop=0&step=1&view=evidence");
  await expect(page.getByRole("heading",{level:1,name:"Linked run unavailable"})).toBeVisible();
  await page.locator("#ui-source-notices summary").click();
  fail=false;await page.getByRole("button",{name:"Retry workspace"}).click();
  await loaded(page);
  await expect(page.getByLabel("Stage",{exact:true})).toHaveValue("1");
  expect(new URL(page.url()).hash).toContain("namespace=provider0");
});

test("detail retry preserves historical state pane",async({page})=>{
  let fail=true;
  await page.route("**/api/presentation/v1/resource?**",async route=>{
    if(fail)await route.abort("failed");else await route.continue();
  });
  await page.goto(scopedLegacy+"&loop=0&step=1&pane=state");
  await expect(page.getByRole("button",{name:"Retry selected run"})).toBeVisible();
  fail=false;await page.getByRole("button",{name:"Retry selected run"}).click();
  await loaded(page);
  await page.getByRole("dialog",{name:"Saved state"}).getByRole("button",{name:"Raw JSON",exact:true}).click();
  await expect(page.getByRole("dialog",{name:"Saved state"}).locator("pre")).toContainText('"weight": 9');
});

test("successful identical refresh clears prior stale warning",async({page})=>{
  let fail=false;
  await page.route("**/api/presentation/v1/resource?**",async route=>{
    if(fail)await route.abort("failed");else await route.continue();
  });
  await page.goto(scopedLegacy);await loaded(page);
  fail=true;await page.getByRole("button",{name:"Refresh",exact:true}).click();
  await expect(page.getByText(/Live evidence could not refresh/)).toBeVisible();
  await expect(page.getByRole("button",{name:"Refresh",exact:true})).toBeEnabled();
  fail=false;await page.getByRole("button",{name:"Refresh",exact:true}).click();
  await expect(page.getByRole("button",{name:"Refresh",exact:true})).toBeEnabled();
  await expect(page.getByText(/Live evidence could not refresh/)).toHaveCount(0);
  await loaded(page);
});

test("malformed explicit stage never silently resolves a different stage",async({page})=>{
  await page.goto(scopedLegacy+"&loop=-1&step=1");
  await expect(page.getByText(/invalid workflow selection/i)).toBeVisible();
  await expect(page.getByRole("heading",{level:1,name:legacyTitle})).toHaveCount(0);
});

test("clearing selection removes stale metadata and legacy target",async({page})=>{
  await page.goto(scopedLegacy);await loaded(page);
  await expect(page.locator("#ui-meta")).not.toBeEmpty();
  const link=page.getByRole("link",{name:"Legacy workspace"});
  await expect(link).toHaveAttribute("href",/run=provider0/);
  await page.evaluate(()=>{location.hash=""});
  await expect(page.getByRole("heading",{level:1,name:"Select a run"})).toBeVisible();
  await expect(page.locator("#ui-meta")).toBeEmpty();
  await expect(link).toHaveAttribute("href","/");
});

test("explicit legacy external relationship resolves and labels saved review without implementation claims",async({page})=>{
  await page.goto(scopedLegacy);await loaded(page);
  const relations=page.getByRole("region",{name:"Run relationships"});
  await expect(relations.getByText(/review link does not establish which implementation ran/i)).toBeVisible();
  const link=relations.getByRole("link",{name:"Review campaign: Archived calibration review"});
  await expect(link).toHaveAttribute("href",/source=archive&key=fixture-archive/);
  await link.click();
  await expect(page.getByRole("heading",{level:1,name:"Archived calibration review"})).toBeVisible();
  const back=relations.getByRole("link",{name:"Reviewed external results: Historical weigh station observations"});
  await expect(back).toHaveAttribute("href",/source=provider&key=heldout-trial.*namespace=provider0/);
  await back.click();
  await loaded(page);
});

test("deep link opens a previously collapsed relationship branch and reveals selected run",async({page})=>{
  await page.setViewportSize({width:1200,height:480});
  await page.addInitScript(()=>localStorage.setItem("researcher.semantic.navigation.v1",JSON.stringify({all:false,open:{unlinked:false,campaigns:false,standalone:false}})));
  await page.goto(scopedLegacy);await loaded(page);
  const selected=page.locator("#ui-run-list [aria-current=page]");
  await expect(selected).toHaveCount(1);
  await expect(selected).toBeVisible();
  await expect.poll(async()=>{
    const row=await selected.boundingBox(),rail=await page.locator("#ui-library").boundingBox();
    return !!row&&!!rail&&row.y>=rail.y-1&&row.y+row.height<=rail.y+rail.height+1;
  }).toBe(true);
});

test("clear profile filter restores saved metric options",async({page})=>{
  await page.goto(scopedLegacy);await loaded(page);
  await page.getByText("More filters",{exact:true}).click();
  const profile=page.locator("#ui-profile-filter");
  const metric=page.locator("#ui-metric-filter");
  await expect(metric.locator("option[value=accuracy]")).toHaveCount(1);
  await profile.selectOption("legacy fixture");
  await expect(metric.locator("option[value=accuracy]")).toHaveCount(0);
  await page.getByRole("button",{name:"Clear filters",exact:true}).click();
  await expect(profile).toHaveValue("");
  await expect(metric.locator("option[value=accuracy]")).toHaveCount(1);
});

test("saved record link requires exact listed profile and record ID",async({page})=>{
  await page.goto("/ui#source=archive&key=fixture-linked-record&view=overview");
  await expect(page.getByRole("heading",{level:1,name:"Archived review linked to saved experiment"})).toBeVisible();
  const inspect=page.getByRole("button",{name:"Inspect record",exact:true});
  await expect(inspect).toBeVisible();
  await inspect.click();
  await expect(page.getByRole("dialog")).toBeVisible();
  const params=new URLSearchParams(new URL(page.url()).hash.slice(1));
  expect(params.get("source")).toBe("record");
  expect(params.get("profile")).toBe("alpha");
  expect(params.get("key")).toBeTruthy();
  expect(params.get("key")).not.toBe("unavailable-record");
  // No inference that synthetic saved-record section order is a temporal event.
  await page.getByRole("dialog").getByRole("button",{name:"Close",exact:true}).click();
  await expect(page.locator("#ui-state")).toBeDisabled();
  await expect(page.locator("#ui-changes")).toBeDisabled();
});

test("changing recorded stage preserves the evidence context",async({page})=>{
  await page.goto("/ui#source=provider&key=heldout-trial&view=evidence&namespace=provider0&loop=0&step=1");
  await loaded(page);
  await page.getByLabel("Stage",{exact:true}).selectOption("0");
  await expect(page.locator("#ui-main")).toHaveAttribute("aria-busy","false");
  await expect(page.getByRole("button",{name:"Evidence",exact:true})).toHaveAttribute("aria-current","page");
  expect(new URLSearchParams(new URL(page.url()).hash.slice(1)).get("step")).toBe("0");
});

test("live queue refresh removes departed jobs despite unrelated provider failures",async({page})=>{
  let liveRequests=0;
  await page.route("**/api/presentation/v1/resources?**",async route=>{
    const url=new URL(route.request().url());
    if(url.searchParams.get("source")!=="workspace"||url.searchParams.get("live")!=="true")return route.continue();
    const actual=await route.fetch(),data=await actual.json();
    // Simulate a healthy queue that no longer lists one old job while an
    // unrelated provider is unavailable. Other real rows and alerts retained.
    data.runs=data.runs.filter((row:{source:string,title:string})=>!(row.source==="execution"&&row.title==="Offline prerequisite"));
    liveRequests++;
    await route.fulfill({response:actual,json:data});
  });
  await page.clock.install();
  await page.goto(scopedLegacy);await loaded(page);
  await page.getByRole("searchbox",{name:"Find a run"}).fill("Offline prerequisite");
  const row=page.locator("#ui-run-list").getByRole("link",{name:/Offline prerequisite/});
  await expect(row).toBeVisible();
  await page.clock.runFor(15_100);
  await expect.poll(()=>liveRequests).toBeGreaterThan(0);
  await expect(row).toHaveCount(0);
  await page.getByRole("searchbox",{name:"Find a run"}).fill(legacyTitle);
  await expect(page.locator("#ui-run-list").getByRole("link",{name:new RegExp(legacyTitle)})).toBeVisible();
});
