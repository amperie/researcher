import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { compilePlan } from "../../web/static/ui/presentation/plan.js";
import { compareMetric, formatMeasure, objectiveLabel } from "../../web/static/ui/semantic-components/format.js";

const fixture=JSON.parse(fs.readFileSync(new URL("../../researcher/semantic-fixtures-v1.json",import.meta.url),"utf8")).valid;
const doc=()=>structuredClone(fixture);

test("all 18 components compile, priority and semantic order independent of arrays",()=>{
  const input=doc(), original=structuredClone(input);
  const p=compilePlan(input);
  assert.equal(p.fallback,false);
  assert.equal(p.issues.length,0);
  assert.equal(p.sections.length,18);
  assert.equal(new Set(p.sections.map(s=>s.model.type)).size,18);
  assert.deepEqual(input,original);
  const reversed=doc();reversed.sections.reverse();reversed.models.reverse();reversed.actions.reverse();
  assert.deepEqual(compilePlan(reversed).sections.map(s=>s.section.id),p.sections.map(s=>s.section.id));
  assert.equal(p.sections[0].model.type,"status"); // partial evidence must qualify the finding
});
test("bad version, identity, unknown model, incompatible mode, valid siblings",()=>{
  const unknown=doc();unknown.api="researcher.presentation/900";
  assert.equal(compilePlan(unknown).fallback,true);
  unknown.api=fixture.api;unknown.resource.id="run\n";
  assert.equal(compilePlan(unknown).fallback,true);
  const partial=doc();partial.models[0].type="runtime_plugin_script";
  partial.sections[4].options={mode:"graph"};
  partial.models[15].action_refs="not-an-array";
  const plan=compilePlan(partial);
  assert.equal(plan.fallback,false);
  assert.equal(plan.sections.length,15);
  assert(plan.issues.length>=3);
  assert(plan.sections.some(s=>s.model.type==="metric_comparison"));
});
test("ambiguous scope/refs or action do not become clickable",()=>{
  const d=doc();
  d.models.push({id:"invalid-competitor",type:"artifact_list",items:[{ref:"predictions-12",label:"Other",kind:"table",handle:"../escape"}]});
  d.actions[0].resource_ref="provider1~different";
  const plan=compilePlan(d);
  assert.equal(plan.items.has("predictions-12"),false);
  assert.equal(plan.actions.has("artifact-action"),false);
  assert.equal(plan.actions.has("refresh"),false);
  assert(!plan.sections.some(s=>s.model.id==="mae-1"));
});
test("partially invalid section is not silently normalized into a different mode",()=>{
  const p=doc();
  p.sections[4].options={mode:"line"};
  p.models[4].comparison={status:"unknown",reason:"Missing protocol"};
  assert(!compilePlan(p).sections.some(s=>s.model.id==="series-1"));
  p.sections[4].options={mode:"table"};
  assert(compilePlan(p).sections.some(s=>s.model.id==="series-1"));
});
test("explicit formats, no double percent or missing-as-zero",()=>{
  assert.equal(formatMeasure(0.034,{kind:"fraction",precision:1},"fraction").text,"3.4% fraction");
  assert.equal(formatMeasure(3.4,{kind:"percent",precision:1},"%").text,"3.4%");
  assert.equal(formatMeasure(2,{kind:"count",precision:1},null,3).text,"2 / 3 (66.7%)");
  assert.equal(formatMeasure(0,{kind:"decimal"},null).missing,false);
  assert.equal(formatMeasure(null,{kind:"decimal"},null,undefined,"Not collected").text,"Not collected");
  assert.equal(formatMeasure(11,{kind:"fraction"},null).missing,true);
});
test("declared objective and comparability govern real delta, ties and zero baseline",()=>{
  const m=doc().models[2];
  assert.match(compareMetric(m).interpretation,/Better/);
  assert.match(compareMetric(m).absolute,/-0.832/);
  m.objective={kind:"maximize"};
  assert.match(compareMetric(m).interpretation,/Worse/);
  m.baseline.value=0;
  assert.equal(compareMetric(m).relative,undefined);
  m.value=0;
  assert.match(compareMetric(m).interpretation,/Equal/);
  m.objective={kind:"target",target_range:{min:0,max:1}};
  assert.match(objectiveLabel(m.objective),/Target range/);
  m.value=1.5;m.baseline.value=.5;
  assert.match(compareMetric(m).interpretation,/Farther/);
  m.comparison={status:"unknown",reason:"No protocol"};
  assert.equal(compareMetric(m),null);
});
test("fraction difference is percentage points; no invented baseline",()=>{
  const m=doc().models[2];
  m.format={kind:"fraction",precision:1};m.value=.034;m.baseline.value=.058;
  assert.match(compareMetric(m).absolute,/-2.4 percentage points/);
  delete m.baseline;
  assert.equal(compareMetric(m),null);
});

test("equal-priority comparison comes immediately after objective, before interpretation",()=>{
  const d=doc();
  for (const s of d.sections) if (["understand_objective","understand_finding","compare_outcomes"].includes(s.intent)) {
    s.priority="primary";s.disclosure="default";
  }
  const p=compilePlan(d);
  assert.deepEqual(p.sections.filter(s=>s.section.priority==="primary").map(s=>s.section.intent),
    ["monitor_health","understand_objective","compare_outcomes","understand_finding"]);
});

test("stale malformed scientific claims, targets and unbound forms fail locally",()=>{
  const d=doc();
  const finding=d.models.find(m=>m.type==="finding");
  finding.status="verified";
  delete finding.evidence_refs;
  const metric=d.models.find(m=>m.type==="metric_comparison");
  metric.objective={kind:"target",target_range:{min:20,max:1}};
  const form=d.models.find(m=>m.type==="form");
  const noInput=d.actions.find(a=>a.kind==="refresh");
  form.action_ref=noInput.id;
  const p=compilePlan(d);
  assert.equal(p.fallback,false);
  assert(!p.sections.some(s=>["finding","metric_comparison","form"].includes(s.model.type)));
  assert(p.sections.some(s=>s.model.type==="objective"));
});

test("nonzero measured differences do not round to a false zero",()=>{
  const m=doc().models.find(m=>m.type==="metric_comparison");
  m.value=0.999999;m.baseline.value=1;m.format.precision=3;
  const delta=compareMetric(m);
  assert.match(delta.interpretation,/Better/);
  assert.match(delta.absolute,/-1\.000e-6/);
  assert(!delta.relative.includes("-0.00%"));
});

test("urgent source limitation and required intervention are never hidden by disclosure",()=>{
  const d=doc();
  const st=d.sections.find(s=>s.intent==="monitor_health");
  st.priority="diagnostic";st.disclosure="on_demand";
  const iv=d.sections.find(s=>s.intent==="resolve_intervention");
  iv.priority="advanced";iv.disclosure="on_demand";
  d.models.find(m=>m.type==="intervention").status="required";
  const original=structuredClone(d);
  const p=compilePlan(d);
  assert.deepEqual(d,original);
  assert.deepEqual(p.sections.slice(0,2).map(({section})=>[section.intent,section.priority,section.disclosure]),
    [["monitor_health","primary","default"],["resolve_intervention","primary","default"]]);
});

test("generated catalog and trusted registry contain the same exhaustive model set",async()=>{
  const {registry,modelLabel}=await import("../../web/static/ui/registry/renderers.js");
  const {COMPONENT_CATALOG}=await import("../../web/static/ui/contracts/generated.js");
  assert.deepEqual(Object.keys(registry).sort(),COMPONENT_CATALOG.components.map(c=>c.model).sort());
  for (const m of fixture.models) assert.equal(modelLabel(m),registry[m.type].label(m));
});

test("campaign and parent fallback do not cross profiles",async()=>{
  const {buildLibrary}=await import("../../web/static/ui/shell/library.js");
  const row=(source,id,profile,kind,legacy={})=>({
    source,namespace:"",profile:"",key:id,id:"scope-"+id,legacy_id:id,
    title:id,status:source==="execution"?"succeeded":"recorded",kind,last:"2026-01-01",trials:[],
    legacy:{profile,...legacy},
  });
  const alpha=row("history","history-alpha","alpha","Campaign",{campaign_id:"shared"});
  const beta=row("execution","job-beta","beta","Run",{campaign_id:"shared",requestMode:"full",parent:"history-alpha"});
  const gamma=row("execution","job-gamma","gamma","Run",{campaign_id:"shared",requestMode:"full"});
  let result=buildLibrary([alpha,beta,gamma]);
  assert.equal(result.byId.get(beta.id).parent,undefined);
  assert.equal(result.byId.get(gamma.id).parent,undefined);
  assert.equal(result.relationships.get(alpha.id),undefined);
  const betaCampaign=row("history","history-beta","beta","Campaign",{campaign_id:"shared"});
  result=buildLibrary([alpha,beta,betaCampaign]);
  assert.equal(result.byId.get(beta.id).parent,betaCampaign.id);
  assert.equal(result.relationships.get(betaCampaign.id)[0].target.id,beta.id);
  assert.equal(result.relationships.get(alpha.id),undefined);
  const archive=row("archive","archive-key","beta","Research");
  const origin=row("provider","origin","alpha","Study",{external:[{role:"review",archive:"archive-key",profile:"beta"}]});
  result=buildLibrary([origin,archive]);
  assert.equal(result.byId.get(origin.id).parent,archive.id);
  origin.legacy.external[0].profile="gamma";
  result=buildLibrary([origin,archive]);
  assert.equal(result.byId.get(origin.id).parent,undefined);
  assert.equal(result.relationships.get(archive.id),undefined);
});

test("action-specific API rejects inconsistent success and orphan reports",async()=>{
  const {api}=await import("../../web/static/ui/api/client.js");
  const previousFetch=globalThis.fetch, previousWindow=globalThis.window;
  globalThis.window={setTimeout};
  const response=value=>{globalThis.fetch=async()=>new Response(JSON.stringify(value));};
  const scope={source:"record",namespace:"",profile:"alpha",key:"source",id:"scope-source",legacy_id:"source"};
  const edit={record_id:"",title:"Handoff",launch_direction:"direction",suggested_direction:"direction",rationale:"",user_notes:"",snippets:[]};
  const seed={record_id:"",title:"Seed",research_direction:"direction",proposal_template:{name:"proposal"},planning_notes:"",snippets:[]};
  try {
    response({handoff:{record_id:"saved",source_experiment_record_id:"source"},saved_handoffs:[]});
    await assert.rejects(api.saveHandoff(scope,edit),{status:422});
    const saved={...edit,record_id:"saved",source_experiment_record_id:"source",copy_command:"uv run ...",prompt_preview:"Preview",updated_at:"now"};
    response({handoff:saved,saved_handoffs:[{...saved,title:"Other"}]});
    await assert.rejects(api.saveHandoff(scope,edit),{status:422});
    response({handoff:saved,saved_handoffs:[saved]});
    assert.equal((await api.saveHandoff(scope,edit)).handoff.record_id,"saved");
    const savedSeed={...seed,record_id:"seed",source_experiment_record_id:"source",copy_command:"uv run ...",prompt_preview:"Preview",updated_at:"now"};
    response({proposal_seed:savedSeed,saved_proposal_seeds:[savedSeed],draft:{...seed,prompt_preview:"Preview",source_experiment_record_id:"other",profile_name:"alpha"}});
    await assert.rejects(api.saveSeed(scope,seed),{status:422});
    response({proposal_seed:savedSeed,saved_proposal_seeds:[savedSeed],draft:{...seed,prompt_preview:"Preview",source_experiment_record_id:"source",profile_name:"alpha"}});
    assert.equal((await api.saveSeed(scope,seed)).proposal_seed.record_id,"seed");
    const counts={orphan_chroma_records:1,orphan_neo4j_records:0,orphan_artifact_metadata_records:0,orphan_artifact_storage_objects:0};
    const deleted={chroma_records:1,neo4j_records:0,artifact_metadata_records:0,artifact_storage_objects:0};
    response({mode:"scan",totals:counts,profiles:[{complete:true}],errors:[]});
    await assert.rejects(api.scanOrphans(),{status:422});
    response({mode:"scan",totals:counts,profiles:[{profile_name:"alpha",complete:true,counts:{...counts,orphan_chroma_records:0},errors:[]}],errors:[]});
    await assert.rejects(api.scanOrphans(),{status:422});
    const profile={profile_name:"alpha",complete:true,counts,errors:[]};
    response({mode:"scan",totals:counts,profiles:[profile],errors:[]});
    assert.equal((await api.scanOrphans()).totals.orphan_chroma_records,1);
    response({mode:"delete",totals:counts,deleted,profiles:[],errors:[]});
    await assert.rejects(api.deleteOrphans(true),{status:422});
    response({mode:"delete",totals:counts,deleted,profiles:[{...profile,deleted}],errors:[]});
    assert.equal((await api.deleteOrphans(true)).deleted.chroma_records,1);
  } finally {
    globalThis.fetch=previousFetch;
    if(previousWindow===undefined)delete globalThis.window;else globalThis.window=previousWindow;
  }
});

test("saved vector projection distinguishes errors, missing and unchecked evidence",async()=>{
  const {chromaStatus}=await import("../../web/static/ui/diagnostics/record.js");
  assert.equal(chromaStatus({record:{error:"Backend unavailable"}}),"Unavailable: Backend unavailable");
  assert.equal(chromaStatus({record:null}),"Missing");
  assert.equal(chromaStatus({}),"Not checked");
  assert.equal(chromaStatus({record:{id:"saved"}}),"Present");
});

test("deep and cyclic legacy relationships remain searchable without unsafe coercion",async()=>{
  const {buildLibrary,rootId,matches}=await import("../../web/static/ui/shell/library.js");
  const row=(i,parent)=>({source:"execution",namespace:"",profile:"",key:"job-"+i,id:"scope-"+i,
    legacy_id:"job-"+i,title:"Run "+i,status:"recorded",kind:"Run",last:"2026-01-01",trials:[],
    legacy:{profile:"alpha",parent,campaign_id:{toString:null},display_fields:{malformed:{toString:null},tags:["searchable",2]}}});
  const rows=Array.from({length:5000},(_,i)=>row(i,i?"job-"+(i-1):undefined));
  const library=buildLibrary(rows),last=library.byId.get("scope-4999");
  assert.equal(rootId(last,library),"scope-0");
  assert.equal(library.depths.get(last.id),4999);
  assert(matches(last,{search:"searchable",source:"",status:"",profile:"",year:"",campaign:"",machine:"",multi:false,metric:""},library));
  rows[0].legacy.parent="job-4999";
  const cyclic=buildLibrary(rows);
  assert.equal(cyclic.roots.length,1);
  assert.equal(cyclic.entries.length,5000);
  assert.equal(new Set(cyclic.rootsById.values()).size,1);
});

test("actionable evidence is resolved from validated sections and actions only",async()=>{
  const {reachableEvidence}=await import("../../web/static/ui/presentation/plan.js");
  const d=doc();
  const ref="predictions-12";
  assert(reachableEvidence(compilePlan(d),ref));
  d.models.push(null);
  assert(reachableEvidence(compilePlan(d),ref));
  d.models.push({id:"ambiguous",type:"artifact_list",items:[{ref,label:"Other",kind:"table",handle:"../escape"}]});
  assert.equal(reachableEvidence(compilePlan(d),ref),undefined);
  const hidden=doc();
  hidden.sections=[];hidden.actions=[];
  assert.equal(reachableEvidence(compilePlan(hidden),ref),undefined);
});

test("invalid root state reason cannot be rendered as a trusted status",()=>{
  const d=doc();d.state="partial";d.state_reason={toString:null};
  assert.equal(compilePlan(d).fallback,true);
  delete d.state_reason;assert.equal(compilePlan(d).fallback,true);
});
