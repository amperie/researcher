/** Adversarial integration regressions; all persistence is disposable fixture state. */
import {test,expect,type Page,type APIRequestContext} from "@playwright/test";
const archive="/ui#source=archive&key=fixture-archive&view=overview";
async function savedRoute(request:APIRequestContext){
  const rows=await(await request.get("/api/presentation/v1/resources",{params:{source:"record"}})).json();
  const target=rows.runs.find((row:{profile:string,legacy:{experiment_id?:string}})=>row.profile==="alpha"&&row.legacy.experiment_id==="exp");
  expect(target).toBeTruthy();
  return {url:"/ui#source=record&key="+encodeURIComponent(target.key)+"&profile=alpha&view=overview",key:target.key as string};
}
async function ready(page:Page){await expect(page.locator("#ui-main")).toHaveAttribute("aria-busy","false");}
async function openEditor(page:Page,mode:"Handoff"|"Proposal seed"){
  await page.getByRole("button",{name:"Record tools",exact:true}).click();
  const dialog=page.getByRole("dialog",{name:"Saved record inspector"});
  await dialog.getByRole("button",{name:mode,exact:true}).click();
  await dialog.getByRole("button",{name:"New from run",exact:true}).click();return dialog;
}
for(const direction of ["back","forward"] as const){
test("pending persisted handoff cannot be silently abandoned by browser "+direction,async({page,request})=>{
  const target=await savedRoute(request);
  await page.goto(archive);await ready(page);
  await page.goto(target.url);await ready(page);
  if(direction==="forward"){await page.goto(archive);await ready(page);await page.goBack();await ready(page);}
  const hash=new URL(page.url()).hash;
  const dialog=await openEditor(page,"Handoff");
  await dialog.getByRole("textbox",{name:"Title",exact:true}).fill("Final audit pending handoff");
  await dialog.getByLabel("Launch direction",{exact:true}).fill("Synthetic navigation during confirmed persistence");
  let release!:()=>void;const gate=new Promise<void>(resolve=>release=resolve);
  let persisted!:(data:unknown)=>void;const persistedResponse=new Promise<unknown>(resolve=>persisted=resolve);
  let writes=0;
  await page.route("**/handoffs",async route=>{
    writes++; // Persist in disposable fixture, then withhold acknowledgement.
    const response=await route.fetch();persisted(await response.json());await gate;
    await route.fulfill({response}).catch(()=>{});
  });
  try{
    await dialog.getByRole("button",{name:"Save handoff",exact:true}).click();
    expect((await persistedResponse as {handoff:{title:string}}).handoff.title).toBe("Final audit pending handoff");
    await expect(dialog.getByRole("button",{name:"Close",exact:true})).toBeDisabled();
    await page.keyboard.press("Escape");await expect(dialog).toBeVisible();
    await page.evaluate(direction=>history[direction](),direction);
    await expect(dialog.getByText(/A write is still pending/)).toBeVisible();
    await expect.poll(()=>new URL(page.url()).hash).toBe(hash);
    await expect(dialog).toBeVisible();await expect(dialog.getByText(/Saving handoff/)).toBeVisible();
  }finally{release();}
  await expect(dialog.getByText(/Saved handoff. The exact CLI command is ready to copy/)).toBeVisible();
  expect(writes).toBe(1);await expect(dialog.getByRole("button",{name:"Copy CLI command",exact:true})).toBeEnabled();
  await dialog.getByRole("button",{name:"Close",exact:true}).click();await expect(dialog).not.toBeVisible();
});
}
for(const mode of ["Handoff","Proposal seed"] as const){
  test("malformed acknowledged "+mode.toLowerCase()+" cannot erase draft or claim an exact saved command",async({page,request})=>{
    const target=await savedRoute(request);await page.goto(target.url);await ready(page);
    const dialog=await openEditor(page,mode),title=dialog.getByRole("textbox",{name:"Title",exact:true});
    await title.fill("Unconfirmed synthetic draft");
    if(mode==="Handoff")await dialog.getByLabel("Launch direction",{exact:true}).fill("Independent synthetic direction");
    else await dialog.getByLabel("Proposal template (JSON)",{exact:true}).fill('{"name":"synthetic","hypothesis":"A response needs confirmation."}');
    const incomplete={record_id:"synthetic-unconfirmed",source_experiment_record_id:target.key};
    // Exact ownership alone is not a confirmed save. This write is intercepted.
    await page.route(mode==="Handoff"?"**/handoffs":"**/proposal-seeds",route=>route.fulfill({json:mode==="Handoff"?
      {handoff:incomplete,saved_handoffs:[incomplete]}:{proposal_seed:incomplete,saved_proposal_seeds:[incomplete]}}));
    const save=dialog.getByRole("button",{name:mode==="Handoff"?"Save handoff":"Save proposal seed",exact:true});
    await save.click();await expect(dialog.getByText(/Save could not be confirmed/)).toBeVisible();
    await expect(title).toHaveValue("Unconfirmed synthetic draft");await expect(save).toBeDisabled();
    await expect(dialog.getByRole("button",{name:"Copy CLI command",exact:true})).toBeDisabled();
    await expect(dialog.getByText(/exact CLI command is ready to copy/)).toHaveCount(0);
  });
}
test("malformed scan and empty-profile deletion report do not authorize or confirm maintenance",async({page})=>{
  const totals={orphan_chroma_records:0,orphan_neo4j_records:0,orphan_artifact_metadata_records:0,orphan_artifact_storage_objects:1};
  let mode:"string-count"|"empty-profiles"|"valid"="string-count",deletes=0;
  await page.route("**/api/admin/orphans/scan",async route=>{
    // For the valid state, use a real fixture report, as exact profile-level
    // counts/shape are part of the existing response contract.
    const actual=await route.fetch(),data=await actual.json();
    if(data.profiles.length&&data.totals.orphan_artifact_storage_objects===0){
      data.profiles[0].counts.orphan_artifact_storage_objects=1;data.totals.orphan_artifact_storage_objects=1;
      data.profiles[0].orphans.artifact_storage_keys=["synthetic-orphan"];// intercepted report only
    }
    if(mode==="empty-profiles")data.profiles=[];
    if(mode==="string-count")data.totals.orphan_artifact_storage_objects="1";
    await route.fulfill({response:actual,json:data});
  });
  await page.route("**/api/admin/orphans/delete",route=>{
    deletes++; // No actual deletion is performed by this regression.
    return route.fulfill({json:{mode:"delete",profiles:[],errors:[],totals,deleted:{
      chroma_records:0,neo4j_records:0,artifact_metadata_records:0,artifact_storage_objects:1,
    }}});
  });
  await page.goto("/ui");await page.getByRole("button",{name:"System",exact:true}).click();
  const dialog=page.getByRole("dialog",{name:"System and storage"});
  const scan=dialog.getByRole("button",{name:"Scan for orphans",exact:true}),review=dialog.getByRole("button",{name:"Review deletion",exact:true});
  await scan.click();await expect(dialog.getByText(/Scan failed/)).toBeVisible();await expect(review).toBeDisabled();
  mode="empty-profiles";await scan.click();await expect(dialog.getByText(/Scan incomplete|Scan failed/)).toBeVisible();await expect(review).toBeDisabled();
  expect(deletes).toBe(0);
  mode="valid";await scan.click();await expect(review).toBeEnabled();await review.click();
  await dialog.getByRole("checkbox",{name:/stopped writers/}).check();
  await dialog.getByRole("button",{name:"Rescan and delete orphans",exact:true}).click();
  await expect(dialog.getByText(/Deletion could not be confirmed|Deletion returned errors or incomplete evidence/)).toBeVisible();
  await expect(dialog.getByText(/Deletion report received/)).toHaveCount(0);await expect(review).toBeDisabled();expect(deletes).toBe(1);
});
test("late Ask cannot leak through reopened dialog; citation bounds and duplicates are filtered",async({page})=>{
  let release!:()=>void;const delay=new Promise<void>(resolve=>release=resolve);
  let arrived!:()=>void;const requestArrived=new Promise<void>(resolve=>arrived=resolve);let calls=0;
  await page.route("**/runs/fixture-archive/ask",async route=>{
    calls++;
    if(calls===1){arrived();await delay;await route.fulfill({json:{answer:"STALE ANSWER",sources:[]}}).catch(()=>{});}
    else await route.fulfill({json:{answer:"Current synthetic answer",sources:[
      {loop:0,step:0,title:"Loop 1 · Step 1"},{loop:0,step:0,title:"Duplicate"},{loop:999,step:0,title:"Out of bounds"},
    ]}});
  });
  await page.goto(archive);await ready(page);const trigger=page.getByRole("button",{name:"Ask archive",exact:true});
  await trigger.click();const dialog=page.getByRole("dialog",{name:"Ask archive"});
  try{
    await dialog.getByLabel("Question",{exact:true}).fill("First question");
    await dialog.getByRole("button",{name:"Ask archive",exact:true}).click();await requestArrived;
    await page.keyboard.press("Escape");await expect(dialog).not.toBeVisible();await trigger.click();
    await dialog.getByLabel("Question",{exact:true}).fill("Second question");
    await dialog.getByRole("button",{name:"Ask archive",exact:true}).click();
    await expect(dialog.getByText("Current synthetic answer",{exact:true})).toBeVisible();
  }finally{release();}
  await expect(dialog.getByText("STALE ANSWER",{exact:true})).toHaveCount(0);
  await expect(dialog.getByText("Duplicate",{exact:true})).toHaveCount(0);
  await expect(dialog.getByText("Out of bounds",{exact:true})).toHaveCount(0);
  await dialog.getByRole("button",{name:/Loop 1.*Step 1.*Reference evidence/}).click();await ready(page);
  expect(new URL(page.url()).hash).toContain("source=archive&key=fixture-archive&view=evidence&loop=0&step=0");
});
test("wrong saved record bundle identity is rejected before displaying any editor",async({page,request})=>{
  const target=await savedRoute(request);await page.goto(target.url);await ready(page);
  await page.route("**/api/runs/alpha/"+encodeURIComponent(target.key),async route=>{
    const response=await route.fetch(),data=await response.json();data.run.record.record_id="other-record";
    await route.fulfill({response,json:data});
  });
  await page.getByRole("button",{name:"Record tools",exact:true}).click();
  const dialog=page.getByRole("dialog",{name:"Saved record inspector"});
  await expect(dialog.getByText(/Saved record unavailable/)).toBeVisible();
  await expect(dialog.getByRole("button",{name:"Handoff",exact:true})).toHaveCount(0);
  await expect(dialog.getByRole("button",{name:"Retry",exact:true})).toBeVisible();
});
test("long list expansion preserves keyboard focus on a newly revealed run",async({page})=>{
  await page.goto("/ui");await expect(page.locator("#ui-freshness")).not.toHaveText("Loading sources…");
  await page.getByRole("button",{name:"All runs",exact:true}).click();
  const links=page.locator("#ui-run-list a[data-row-id]");
  await expect(links).toHaveCount(80);
  const previousIds=await links.evaluateAll(nodes=>nodes.map(node=>(node as HTMLElement).dataset.rowId));
  const more=page.getByRole("button",{name:"Show more runs",exact:true});
  await more.focus();await page.keyboard.press("Enter");
  await expect.poll(()=>links.count()).toBeGreaterThan(80);
  const focused=page.locator("#ui-run-list a:focus");
  await expect(focused).toHaveCount(1);
  const focusedId=await focused.getAttribute("data-row-id");
  expect(previousIds).not.toContain(focusedId);
  await expect(focused).toBeInViewport();
  const last=(await links.last().locator(".ui-row-title").textContent())!.trim();
  await page.getByRole("searchbox",{name:"Find a run"}).fill(last);
  await expect(page.locator("#ui-run-list a")).toContainText([last]);
});
test("malformed host listing and nested trials are quarantined without hiding healthy independent rows",async({page})=>{
  await page.route("**/api/presentation/v1/resources?**",async route=>{
    if(new URL(route.request().url()).searchParams.get("source")!=="workspace")return route.continue();
    const actual=await route.fetch(),data=await actual.json();
    const parent=data.runs.find((row:{title:string})=>row.title==="Historical weigh station observations");
    expect(parent).toBeTruthy();
    const invalidTrial={...parent,id:"synthetic-invalid-trial",legacy_id:"invalid-trial",title:"Invalid nested trial",
      parent:parent.id,loop:0,step:0,legacy:null};
    delete invalidTrial.trials;
    parent.trials.push(invalidTrial);
    data.runs.push({...parent,id:"synthetic-invalid-row",legacy_id:"invalid-row",key:"invalid-row",source:"bogus",
      title:"Invalid host listing row",trials:[]});
    await route.fulfill({response:actual,json:data});
  });
  await page.goto(archive);await ready(page);
  await expect(page.locator("#ui-freshness")).toHaveText("Some sources unavailable");
  const rail=page.locator("#ui-run-list"),search=page.getByRole("searchbox",{name:"Find a run"});
  await search.fill("Historical weigh station observations");
  await expect(rail.getByRole("link",{name:/Historical weigh station observations/}).first()).toBeVisible();
  await search.fill("Invalid host listing row");await expect(rail.getByRole("link")).toHaveCount(0);
  await search.fill("Invalid nested trial");await expect(rail.getByRole("link")).toHaveCount(0);
  await page.locator("#ui-source-notices summary").click();
  await expect(page.locator("#ui-source-notices")).toContainText("malformed or duplicate run/trial entries");
  await search.fill("Archived calibration review");
  await expect(rail.getByRole("link",{name:/Archived calibration review/}).first()).toBeVisible();
});

test("non-scalar legacy search and campaign metadata cannot strand the workspace",async({page})=>{
  const errors:string[]=[];page.on("pageerror",error=>errors.push(error.message));
  await page.route("**/api/presentation/v1/resources?**",async route=>{
    if(new URL(route.request().url()).searchParams.get("source")!=="workspace")return route.continue();
    const response=await route.fetch(),data=await response.json();
    const row=data.runs.find((row:{source:string})=>row.source==="execution");
    expect(row).toBeTruthy();
    row.legacy.campaign_id={toString:null};row.legacy.display_fields={object:{toString:null},tags:["synthetic-tag",42]};
    await route.fulfill({response,json:data});
  });
  await page.goto(archive);await ready(page);
  await expect(page.locator("#ui-freshness")).not.toHaveText("Loading sources…");
  await page.getByRole("searchbox",{name:"Find a run"}).fill("synthetic-tag");
  await expect(page.locator("#ui-run-list a[data-row-id]")).toHaveCount(1);
  await page.getByRole("searchbox",{name:"Find a run"}).fill("Archived calibration review");
  await expect(page.locator("#ui-run-list").getByRole("link",{name:/Archived calibration review/}).first()).toBeVisible();
  expect(errors).toEqual([]);
});

test("malformed optional presentation metadata and models preserve healthy evidence; wrong identity fails closed",async({page})=>{
  const errors:string[]=[];page.on("pageerror",error=>errors.push(error.message));
  let wrong=false;
  await page.route("**/api/presentation/v1/resource?**",async route=>{
    const url=new URL(route.request().url());
    if(url.searchParams.get("key")!=="heldout-trial")return route.continue();
    const response=await route.fetch(),data=await response.json();
    data.issues.push(null);data.unavailable_sections.push(null);data.links.push(null);
    data.record_links=[null];
    data.presentation.models.push(null);
    if(wrong)data.presentation.resource.id="unrelated-record";
    await route.fulfill({response,json:data});
  });
  await page.goto("/ui#source=provider&key=heldout-trial&view=overview");await ready(page);
  const metric=page.locator('[data-semantic-model="metric_comparison"]');
  await expect(metric).toBeVisible();
  await page.getByText("Presentation notes",{exact:true}).click();
  await expect(page.getByText(/Malformed or ambiguous host metadata was ignored/)).toBeVisible();
  await metric.getByRole("button",{name:"Held-out arrival errors",exact:true}).click();
  await expect(page.getByRole("dialog").getByRole("button",{name:"Download JSON",exact:true})).toBeEnabled();
  await page.keyboard.press("Escape");
  wrong=true;
  await page.getByRole("button",{name:"Workflow",exact:true}).click();await ready(page);
  await expect(page.getByText(/The presentation does not match the requested resource or view/)).toBeVisible();
  wrong=false;
  await page.getByRole("button",{name:"Retry selected run",exact:true}).click();await ready(page);
  await expect(page.locator('[data-semantic-model="timeline"]')).toBeVisible();
  expect(errors).toEqual([]);
});

test("invalid root state reason exposes original evidence without crashing the shell",async({page})=>{
  const errors:string[]=[];page.on("pageerror",error=>errors.push(error.message));
  await page.route("**/api/presentation/v1/resource?**",async route=>{
    if(new URL(route.request().url()).searchParams.get("key")!=="heldout-trial")return route.continue();
    const response=await route.fetch(),data=await response.json();
    data.presentation.state="partial";data.presentation.state_reason={toString:null};
    await route.fulfill({response,json:data});
  });
  await page.goto("/ui#source=provider&key=heldout-trial&view=overview");await ready(page);
  await expect(page.getByRole("heading",{name:"Presentation unavailable",exact:true})).toBeVisible();
  await expect(page.getByRole("button",{name:"Original evidence",exact:true})).toBeEnabled();
  await page.getByRole("button",{name:"Original evidence",exact:true}).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  expect(errors).toEqual([]);
});
