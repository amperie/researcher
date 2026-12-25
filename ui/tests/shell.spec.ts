/** Actual shell navigation against the disposable host and real provider wire. */
import { test, expect, type Page } from "@playwright/test";

const legacyTitle = "Historical weigh station observations";
const nativeTitle = "Synthetic semantic component gallery";
const partialTitle = "Moisture calibration — malformed optional section";
const fallbackTitle = "Legacy fallback — incompatible presentation";

async function findRun(page: Page, title: string) {
  const search = page.getByRole("searchbox", {name:"Find a run"});
  await search.fill(title);
  const row = page.locator("#ui-run-list").getByRole("link", {name:new RegExp(title)});
  await expect(row).toBeVisible();
  return row;
}
async function choose(page:Page,title:string) {
  const row=await findRun(page,title);
  await row.click();
  await expect(page.getByRole("heading",{level:1,name:title})).toBeVisible();
  await expect(page.locator("#ui-main")).toHaveAttribute("aria-busy","false");
}

test("scoped provider duplicates, old links and browser back", async ({page})=>{
  const errors:string[]=[];page.on("pageerror",e=>errors.push(e.message));
  await page.goto("/ui");
  await choose(page,nativeTitle);
  const first=new URL(page.url()).hash;
  expect(first).toContain("source=provider");
  expect(first).toContain("key=trial-12");
  await choose(page,partialTitle);
  const second=new URL(page.url()).hash;
  expect(second).toContain("key=trial-12");expect(second).not.toBe(first);
  await expect(page.getByText("Presentation notes",{exact:true})).toBeVisible();
  await page.goBack();
  await expect(page.getByRole("heading",{level:1,name:nativeTitle})).toBeVisible();
  await page.goForward();
  await expect(page.getByRole("heading",{level:1,name:partialTitle})).toBeVisible();
  // Historical Outcome (`view=evidence`) links still target the saved event.
  await page.goto("/ui#run=provider0~heldout-trial&loop=0&step=0&view=evidence");
  await expect(page.getByRole("heading",{level:1,name:legacyTitle})).toBeVisible();
  await expect(page.getByRole("button",{name:"Overview",exact:true})).toHaveAttribute("aria-current","page");
  await expect(page.getByLabel("Stage",{exact:true})).toHaveValue("0");
  await page.getByRole("button",{name:"Next",exact:true}).click();
  await expect(page.getByLabel("Stage",{exact:true})).toHaveValue("1");
  expect(errors).toEqual([]);
});

test("failed source does not hide healthy rows, stale selection is ignored",async ({page})=>{
  let release!:()=>void;const delayed=new Promise<void>(r=>release=r);
  let arrived!:()=>void;const seen=new Promise<void>(r=>arrived=r);
  await page.route("**/api/presentation/v1/resources?**",route=>{
    if(new URL(route.request().url()).searchParams.get("source")==="archive")return route.abort("failed");
    return route.continue();
  });
  await page.route("**/api/presentation/v1/resource?**",async route=>{
    const p=new URL(route.request().url()).searchParams;
    if(p.get("namespace")==="provider1"&&p.get("key")==="trial-12"){
      arrived();await delayed;await route.continue().catch(()=>{});
    }else await route.continue();
  });
  await page.goto("/ui");
  const first=await findRun(page,nativeTitle);
  await first.click();
  await seen;
  await choose(page,partialTitle);
  release();
  await expect(page.getByRole("heading",{level:1,name:partialTitle})).toBeVisible();
  await page.locator("#ui-source-notices summary").click();
  await expect(page.locator("#ui-source-notices").getByText("Saved history",{exact:true})).toBeVisible();
  await choose(page,fallbackTitle);
  await expect(page.getByText("Native presentation was unavailable. Showing normalized original evidence.",{exact:true})).toBeVisible();
});

test("mobile browse, keyboard evidence dialog, focus and reflow",async ({page})=>{
  await page.setViewportSize({width:390,height:844});
  await page.goto("/ui");
  await choose(page,legacyTitle);
  await expect(page.locator("body")).toHaveAttribute("data-browsing","false");
  await page.getByRole("button",{name:"Evidence",exact:true}).click();
  const prediction=page.locator("#ui-content").getByRole("button",{name:/Predictions/i}).first();
  await expect(prediction).toBeVisible();
  await prediction.focus();await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).not.toBeVisible();
  await expect(prediction).toBeFocused();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await page.getByRole("button",{name:"Browse runs",exact:true}).click();
  await expect(page.getByRole("searchbox",{name:"Find a run"})).toBeVisible();
  await page.getByRole("button",{name:"All runs",exact:true}).click();
  await expect(page.getByRole("button",{name:"All runs",exact:true})).toHaveAttribute("aria-pressed","true");
  await choose(page,partialTitle);
});


test("missing artifact is explicit and returns focus to the selected evidence",async ({page})=>{
  await page.goto("/ui");
  await choose(page,"Historical missing predictions artifact");
  await page.getByRole("button",{name:"Evidence",exact:true}).click();
  const prediction=page.locator("#ui-content").getByRole("button",{name:/Predictions/i}).first();
  await prediction.click();
  const dialog=page.getByRole("dialog");
  await expect(dialog.getByText(/could not resolve this evidence/i)).toBeVisible();
  await expect(dialog.getByRole("button",{name:"Download JSON"})).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(prediction).toBeFocused();
});

test("workflow cards open the selected stage evidence", async ({page})=>{
  await page.goto("/ui");
  await choose(page,legacyTitle);
  await page.getByRole("button",{name:"Workflow",exact:true}).click();
  const card=page.locator(".ui-stage-card:enabled").first();
  await expect(card).toBeVisible();
  await card.click();
  const dialog=page.getByRole("dialog",{name:"Stage evidence"});
  await expect(dialog.getByText("Complete stage record",{exact:true})).toBeVisible();
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  await expect(page.locator(".ui-workflow-map")).toBeVisible();
});