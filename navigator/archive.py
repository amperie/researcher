"""Read-only projections of researcher evidence."""
import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from researcher.storage import FileStore, runtime_path
import json

from .evidence import attach_jobs, local_code, lookup

ROOT = Path(__file__).resolve().parents[1]
FIELDS = {
    "extensions":"Extension evidence", "director_decision":"Director decision", "scientific_state":"Researcher state", "research_artifacts":"Research artifacts", "paper_digests":"Paper digests",
    "research_papers": "Papers", "research_summary": "Literature review", "ideas": "Ideas",
    "refined_ideas": "Refined ideas", "proposals": "Proposals", "implementation_plans": "Implementation plans",
    "implementations": "Implementations", "experiment_artifacts": "Experiment artifacts",
    "experiment_results": "Experiment results", "evaluation_summary": "Evaluation", "next_steps": "Suggestions",
    "errors": "Errors", "logs": "Logs", "prompt": "Prompt", "prompt_preview": "Prompt preview",
    "metrics": "Metrics", "report": "Report", "proposal": "Proposal", "model": "Model",
    "variant_results": "Variant results", "counts": "Recorded output counts", "next_step_selection": "Next step selection",
    "code": "Code", "lessons": "Lessons", "assessment": "Assessment", "artifacts": "Artifacts",
}
STAGES = {"research_summary":"research", "ideas":"ideate", "refined_ideas":"refine",
          "proposals":"propose_experiments", "implementation_plans":"plan_implementation",
          "implementations":"implement", "experiment_results":"execute_experiment",
          "evaluation_summary":"evaluate", "next_steps":"propose_next_steps"}
def label(value):
    return str(value).replace("_", " ").strip().capitalize()

def fields(value, prefix=""):
    if isinstance(value, dict):
        if value.get("type") in ("thinking","redacted_thinking"): return
        for key, item in value.items():
            if key in ("signature","thinking","profile","profile_config") or key.startswith("_") or key.endswith(("_id","_ids")) or re.search("password|secret|api_key|token$|mongo_url",key,re.I):
                continue
            yield from fields(item, " › ".join(filter(None,[prefix,label(key)])))
    elif isinstance(value,list):
        for i,item in enumerate(value,1):
            yield from fields(item,f"{prefix} · {i}")
    elif value is not None and value != "":
        yield {"label":prefix,"text": ("Yes" if value else "No") if isinstance(value,bool) else str(value)}

def workflow_coverage(events):
    """Classify saved evidence across loops, independently of the scientific result."""
    stages,completed=set(),set()
    for event in events:
        stage=str(event.get('stage','')).lower().replace(' ','_')
        stages.add(stage)
        if event.get('status') in (None,'succeeded','recorded') and not event.get('groups',{}).get('Errors'):
            completed.add(stage)
    if {'research','ideate','implement','evaluate','director'} <= completed and completed & {'execute_experiment','run_experiment'}:
        return 'full'
    if stages & {'implement','implementation','validate','validation','prepare_experiment','execute_experiment',
                 'run_experiment','experiment_result','evaluate','evaluation_summary',
                 'store_results','director','scientific_director','next_step','rank_next_steps','propose_next_steps',
                 'submit_experiment_jobs','check_experiment_jobs','create_model','create_dataset'}:
        return 'partial'
    if stages & {'plan_implementation','implementation_plan','propose_experiments','proposal'}:
        return 'planning'
    if stages & {'research','research_summary','research_artifact','ideate','idea','refine','refined_idea'}:
        return 'partial'
    return 'historical'


def identity(*parts):
    return hashlib.sha256(json.dumps(parts,default=str).encode()).hexdigest()[:24]

def collect(root=ROOT, mongo=True):
    families, alerts, index, pending, prompts = {}, [], {}, [], {}
    scoped_by_legacy = {}
    scoped_by_experiment = {}
    legacy_checkpoints = set()
    legacy_experiments = set()
    def add(profile, data, date, stage, title, summary, groups, source, fallback):
        direction = data.get("research_direction") or data.get("root_research_direction") or title
        family = identity(profile,data.get("root_run_family_id") or fallback)
        legacy = identity(direction,data.get("source_next_step_record_id") or "",data.get("source_proposal_seed_record_id") or "",data.get("campaign_variant_id") or "")
        loop = data.get("checkpoint_run_id")
        ambiguous = False
        experiment = data.get("experiment_id")
        if loop:
            scoped_by_legacy.setdefault((family,legacy),set()).add(loop)
            if experiment:
                scoped_by_experiment.setdefault((family,experiment),set()).add(loop)
            for item in data.get("experiment_results") or []:
                if isinstance(item, dict) and item.get("experiment_id"):
                    scoped_by_experiment.setdefault((family,item["experiment_id"]),set()).add(loop)
        elif source != "Saved checkpoint (file date)":
            exact = scoped_by_experiment.get((family,experiment),set()) if experiment else set()
            matches = exact if experiment else scoped_by_legacy.get((family,legacy),set())
            historical_match = ((family,experiment) in legacy_experiments if exact else (family,legacy) in legacy_checkpoints)
            ambiguous = bool(matches) and (len(matches)!=1 or historical_match)
            # Leave unresolvable records in a separate evidence loop; do not attribute them.
            loop = identity("unresolved archive",legacy) if ambiguous else next(iter(matches)) if matches else legacy
        else:
            loop = legacy
            legacy_checkpoints.add((family,legacy))
            if experiment:
                legacy_experiments.add((family,experiment))
            for item in data.get("experiment_results") or []:
                if isinstance(item, dict) and item.get("experiment_id"):
                    legacy_experiments.add((family,item["experiment_id"]))
        f = families.setdefault(family,dict(id=family,title=data.get("root_research_direction") or direction,profile=profile,loops={}))
        if data.get("inspector_record_id"):
            f.setdefault("record_ids",[]).append(data["inspector_record_id"])
        lineage=any(data.get(k) for k in ("source_next_step_record_id","source_proposal_seed_record_id","campaign_variant_id"))
        steps = f["loops"].setdefault(loop,dict(title=direction,steps=[],lineage=lineage,scoped=bool(data.get("checkpoint_run_id")) or ambiguous))["steps"]
        for key in ("checkpoint_run_id","experiment_id","proposal_name","research_direction"):
            if data.get(key):
                index.setdefault((profile,key,data[key]),{})[(family,loop)]=f["loops"][loop]
        for result in data.get("experiment_results") or []:
            if isinstance(result, dict) and result.get("experiment_id"):
                index.setdefault((profile,"experiment_id",result["experiment_id"]),{})[(family,loop)] = f["loops"][loop]
        steps.append(dict(state={k:v for k,v in data.items() if k in FIELDS or k in ("research_direction","research_mode","trial_context","status","director_history")},date=str(date or ""),stage=label(stage),title=title,summary=summary,groups=groups,source=source))

    state_root = runtime_path(root/"dev/state")
    scoped = sorted(FileStore.match(state_root, "*/runs/*/after_*.json"))
    scoped_aliases = {(path.parents[2], path.parent.name, path.name) for path in scoped}
    for path in scoped + sorted(FileStore.match(state_root, "*/after_*.json")):
        try:
            data=FileStore.load(path)
            stage=path.stem[6:]
            if path.parent.parent.name == "runs":
                profile_name = path.parents[2].name
            else:
                profile_name = path.parent.name
                if (path.parent, data.get("checkpoint_run_id"), path.name) in scoped_aliases:
                    continue
            keys=[k for k,s in STAGES.items() if s==stage]
            keys += {"store_results":["experiment_results"],"rank_next_steps":["next_steps"],"prepare_experiment":["experiment_artifacts"]}.get(stage,[])
            keys += ["errors","logs","prompt","scientific_state","director_decision"]
            groups={FIELDS[k]:list(fields(data[k],FIELDS[k])) for k in keys if data.get(k)}
            extension=(data.get("extensions") or {}).get(stage)
            if extension:
                groups["Extension evidence"]=list(fields(extension, "Extension evidence"))
            summary=" · ".join(f"{len(data[k])} {FIELDS[k].lower()}" if isinstance(data[k],list) else FIELDS[k] for k in keys if data.get(k))
            add(profile_name,data,datetime.fromtimestamp(path.stat().st_mtime,timezone.utc).isoformat(),stage,label(stage),summary or "Checkpoint saved. No step outcome was captured.",groups,"Saved checkpoint (file date)",data.get("research_direction") or path.name)
        except (OSError,ValueError,AttributeError):
            alerts.append(f"Could not read the {label(path.stem[6:])} checkpoint for {path.parent.name}.")
    if mongo:
        from core.utils.profile_loader import list_profiles, load_profile_cached as load_profile
        profiles = list_profiles()
    if mongo and profiles:
        from core.results import ArchiveUnavailable, ExperimentStore
        def configured_profiles():
            for profile in profiles:
                config = load_profile(profile)
                prompts[profile] = config.get("prompts") or {}
                yield profile, config
        try:
            for profile, memory, r in ExperimentStore.archive(configured_profiles()):
                if not memory and r.get("snapshot") and r.get("condition"):continue
                data={**(r.get("metadata") or {}),**(r.get("content") or {})} if memory else r
                if memory and not (data.get("root_run_family_id") or r.get("object_type") in ("pipeline_run","experiment_result")):
                    pending.append((profile,r,data))
                    continue
                if memory and r.get("record_id"):
                    data["inspector_record_id"]=str(r["record_id"])
                kind=r.get("object_type","experiment_result")
                title=r.get("title") or data.get("proposal_name") or label(kind)
                groups={FIELDS[k]:list(fields(data[k],FIELDS[k])) for k in FIELDS if data.get(k)}
                if not groups and memory:
                    groups={"Details":list(fields(r.get("content") or {}))}
                add(profile,data,r.get("created_at") or r.get("inserted_at"),kind,title,r.get("summary") or data.get("assessment") or "Saved experiment evidence.",groups,"Research memory" if memory else "Experiment archive",data.get("experiment_id") or str(r["_id"]))
        except ArchiveUnavailable:
            alerts.append("MongoDB is unavailable. Only local checkpoints are shown." if not any(s["source"]!="Saved checkpoint (file date)" for f in families.values() for l in f["loops"].values() for s in l["steps"]) else "MongoDB stopped responding. Some records are missing.")
    for profile,record,data in pending:
        target=lookup(index,profile,data)
        if target is None: continue
        content=record.get("content") or {}
        groups={"Details":list(fields(content))}
        code=local_code(root,content)
        if code: groups["Code"]=[dict(label="Saved implementation file",text=code)]
        target["steps"].append(dict(date=str(record.get("created_at") or ""),stage=label(record.get("object_type","Evidence")),
            title=record.get("title") or "Supporting evidence",summary=record.get("summary") or "Supporting evidence saved.",groups=groups,source="Linked research memory"))
    attach_jobs(root,index,alerts)
    stage_names={"proposal":"propose_experiments","implementation":"implement","implementation_plan":"plan_implementation","experiment_result":"evaluate","next_step":"propose_next_steps","validation":"validate"}
    for f in families.values():
        loops=list(f["loops"].values())
        for l in loops[:]:
            siblings=[other for other in loops if other["lineage"] and other["title"]==l["title"]]
            if not l["scoped"] and not l["lineage"] and len(siblings)==1 and all(s["stage"]!="Pipeline run" and (not siblings[0]["scoped"] or s["source"]!="Saved checkpoint (file date)") for s in l["steps"]):
                siblings[0]["steps"].extend(l["steps"])
                loops.remove(l)
        for l in loops:
            l.pop("lineage")
            l.pop("scoped")
            for step in l["steps"]:
                key=step["stage"].lower().replace(" ","_")
                template=prompts.get(f["profile"],{}).get(stage_names.get(key,key))
                if template:
                    step["groups"]["Current prompt template"]=list(fields(template,"Profile prompt · current configuration"))
                if key in stage_names or step["source"]=="Experiment archive":
                    for name in ("Assessment","Metrics","Report"):
                        values=step["groups"].get(name,[])
                        if values:
                            step["summary"]=" · ".join(x["label"]+" — "+x["text"][:180] for x in values[:3])
                            break
        for l in loops: l["steps"].sort(key=lambda s:s["date"])
        f["loops"]=sorted(loops,key=lambda l:l["steps"][0]["date"])
    return families,alerts
