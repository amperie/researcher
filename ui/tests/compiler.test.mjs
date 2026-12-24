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
  assert.equal(p.sections[0].model.type,"finding"); // fixture's only primary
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
