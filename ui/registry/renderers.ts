/** Trusted, build-time registry: no provider-defined renderer names or code. */
import type { SemanticModel } from "../contracts/generated.js";
import type { ComponentContext } from "../presentation/types.js";
import { renderObjective, renderFinding, renderHypothesis, renderDecision, renderIntervention, renderProgress, renderStatus } from "../semantic-components/narrative.js";
import { renderMetric, renderComparisonTable, renderSeries, renderMatrix } from "../semantic-components/numeric.js";
import { renderGraph, renderTimeline, renderEvidence, renderArtifacts, renderResources, renderDiagnostics } from "../semantic-components/relationships.js";
import { renderForm } from "../semantic-components/forms.js";

type Registry = {[K in SemanticModel["type"]]:{
  render:(model:Extract<SemanticModel,{type:K}>,ctx:ComponentContext)=>HTMLElement;
  label:(model:Extract<SemanticModel,{type:K}>)=>string;
}};

export const registry:Registry={
  objective:{render:renderObjective,label:()=>"Objective"},
  finding:{render:renderFinding,label:()=>"Finding"},
  metric_comparison:{render:renderMetric,label:m=>m.label},
  comparison_table:{render:renderComparisonTable,label:()=>"Trial comparison"},
  series:{render:renderSeries,label:m=>m.label+" over recorded observations"},
  graph:{render:renderGraph,label:()=>"Relationships"},
  matrix:{render:renderMatrix,label:()=>"Matrix"},
  timeline:{render:renderTimeline,label:()=>"Workflow"},
  progress:{render:renderProgress,label:()=>"Progress"},
  status:{render:renderStatus,label:()=>"Status"},
  hypothesis:{render:renderHypothesis,label:()=>"Hypothesis"},
  decision:{render:renderDecision,label:()=>"Decision"},
  evidence_list:{render:renderEvidence,label:()=>"Supporting evidence"},
  artifact_list:{render:renderArtifacts,label:()=>"Artifacts"},
  resource_list:{render:renderResources,label:()=>"Related resources"},
  intervention:{render:renderIntervention,label:()=>"Intervention"},
  form:{render:renderForm,label:()=>"Form"},
  diagnostics:{render:renderDiagnostics,label:()=>"Original diagnostics"},
};

// Explicit discriminated dispatch lets TypeScript verify every renderer's
// input type. The registry alone decides what component an intent can use.
export function renderModel(model:SemanticModel,ctx:ComponentContext):HTMLElement{
  switch(model.type){
    case "objective":return registry.objective.render(model,ctx);
    case "finding":return registry.finding.render(model,ctx);
    case "metric_comparison":return registry.metric_comparison.render(model,ctx);
    case "comparison_table":return registry.comparison_table.render(model,ctx);
    case "series":return registry.series.render(model,ctx);
    case "graph":return registry.graph.render(model,ctx);
    case "matrix":return registry.matrix.render(model,ctx);
    case "timeline":return registry.timeline.render(model,ctx);
    case "progress":return registry.progress.render(model,ctx);
    case "status":return registry.status.render(model,ctx);
    case "hypothesis":return registry.hypothesis.render(model,ctx);
    case "decision":return registry.decision.render(model,ctx);
    case "evidence_list":return registry.evidence_list.render(model,ctx);
    case "artifact_list":return registry.artifact_list.render(model,ctx);
    case "resource_list":return registry.resource_list.render(model,ctx);
    case "intervention":return registry.intervention.render(model,ctx);
    case "form":return registry.form.render(model,ctx);
    case "diagnostics":return registry.diagnostics.render(model,ctx);
  }
}
export function modelLabel(model:SemanticModel):string{
  // The registry is the sole component-label authority. Exhaustiveness is
  // checked by the discriminated model union, as it is for rendering.
  switch(model.type){
    case "objective":return registry.objective.label(model);
    case "finding":return registry.finding.label(model);
    case "metric_comparison":return registry.metric_comparison.label(model);
    case "comparison_table":return registry.comparison_table.label(model);
    case "series":return registry.series.label(model);
    case "graph":return registry.graph.label(model);
    case "matrix":return registry.matrix.label(model);
    case "timeline":return registry.timeline.label(model);
    case "progress":return registry.progress.label(model);
    case "status":return registry.status.label(model);
    case "hypothesis":return registry.hypothesis.label(model);
    case "decision":return registry.decision.label(model);
    case "evidence_list":return registry.evidence_list.label(model);
    case "artifact_list":return registry.artifact_list.label(model);
    case "resource_list":return registry.resource_list.label(model);
    case "intervention":return registry.intervention.label(model);
    case "form":return registry.form.label(model);
    case "diagnostics":return registry.diagnostics.label(model);
  }
}

export { actionControl as renderAction } from "../semantic-components/common.js";
