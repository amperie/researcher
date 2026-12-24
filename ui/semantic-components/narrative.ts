import type { SemanticObjective, SemanticFinding, SemanticHypothesis, SemanticDecision,
  SemanticIntervention, SemanticProgress, SemanticStatus } from "../contracts/generated.js";
import type { ComponentContext } from "../presentation/types.js";
import { el, append, badge, block, prose, muted, listText, evidenceLinks, actionControl, formatLabel } from "./common.js";

export function renderObjective(m:SemanticObjective,ctx:ComponentContext):HTMLElement{
  const root=block();
  root.append(prose(m.text));
  if(m.context)root.append(muted(m.context));
  if(m.success_criteria?.length)root.append(el("h3","","Success criteria"),listText(m.success_criteria));
  append(root,evidenceLinks(m.evidence_refs,ctx));
  return root;
}
function limitations(values:string[]|undefined):HTMLElement|null{
  if(!values?.length)return null;
  const root=el("div","semantic-qualifier");
  root.append(el("strong","","Limitations"),listText(values));
  return root;
}
export function renderFinding(m:SemanticFinding,ctx:ComponentContext):HTMLElement{
  const root=block();
  root.append(badge(formatLabel(m.status),m.status),prose(m.text));
  if(m.authorship)root.append(muted("Interpretation from "+m.authorship));
  append(root,limitations(m.limitations),evidenceLinks(m.evidence_refs,ctx));
  return root;
}
export function renderHypothesis(m:SemanticHypothesis,ctx:ComponentContext):HTMLElement{
  const root=block();
  root.append(prose(m.text),badge("Evidence: "+formatLabel(m.status),m.status));
  if(m.authorship)root.append(muted("Claim from "+m.authorship));
  append(root,limitations(m.limitations),evidenceLinks(m.evidence_refs,ctx));
  return root;
}
export function renderDecision(m:SemanticDecision,ctx:ComponentContext):HTMLElement{
  const root=block(), qualification=m.status==="proposed"?"Proposed only — not an executed action":formatLabel(m.status);
  root.append(badge(qualification,m.status),prose(m.text));
  if(m.rationale)root.append(el("h3","","Rationale"),prose(m.rationale));
  if(m.next_step)root.append(el("h3","","Next step"),prose(m.next_step));
  if(m.prerequisites?.length)root.append(el("h3","","Prerequisites"),listText(m.prerequisites));
  if(m.authority)root.append(muted("Recorded authority: "+m.authority));
  append(root,evidenceLinks(m.evidence_refs,ctx));
  return root;
}
export function renderIntervention(m:SemanticIntervention,ctx:ComponentContext):HTMLElement{
  const root=block();
  root.append(badge(formatLabel(m.status),m.status),prose(m.text));
  if(m.reason)root.append(prose(m.reason));
  append(root,evidenceLinks(m.evidence_refs,ctx));
  if(m.action_refs?.length){
    const actions=el("div","semantic-actions");
    for(const ref of m.action_refs){
      const action=ctx.plan.actions.get(ref);
      if(action)actions.append(actionControl(action,ctx));
    }
    root.append(actions);
  }
  return root;
}
export function renderStatus(m:SemanticStatus):HTMLElement{
  const root=block();
  root.append(el("strong","",m.label),badge(formatLabel(m.status),m.status));
  if(m.reason)root.append(prose(m.reason));
  if(m.updated_at)root.append(muted("Observed: "+m.updated_at));
  return root;
}
export function renderProgress(m:SemanticProgress):HTMLElement{
  const root=block();
  root.append(badge(formatLabel(m.status),m.status));
  if(m.completed!==undefined&&m.total!==undefined&&m.total>0){
    const bar=el("progress","semantic-progress");
    bar.max=m.total;bar.value=m.completed;
    bar.setAttribute("aria-label","Recorded progress");
    root.append(bar,prose(String(m.completed)+" of "+String(m.total)+" recorded"));
  }else{
    if(["running","queued","indeterminate"].includes(m.status)){
      const bar=el("progress","semantic-progress");
      bar.setAttribute("aria-label","Indeterminate progress");
      root.append(bar);
    }
    root.append(muted("Total progress is not known."));
  }
  if(m.reason)root.append(prose(m.reason));
  if(m.updated_at)root.append(muted("Updated: "+m.updated_at));
  return root;
}
