"""Resolve supporting evidence only when a saved run has a unique match."""
import json
from pathlib import Path
from researcher.storage import runtime_path

def lookup(index, profile, data):
    for key in ("experiment_id","proposal_name","research_direction"):
        matches=index.get((profile,key,data.get(key)),{})
        if len(matches)==1: return next(iter(matches.values()))
    return None

def evidence_path(root, path):
    # Stored filenames may have an absolute prefix from a prior checkout.
    parts = Path(path).parts
    for i in range(len(parts)-1):
        if parts[i:i+2] == ("dev", "experiments"):
            return runtime_path(root / Path(*parts[i:])).resolve()
    return runtime_path(root / path).resolve()


def local_code(root, data):
    path=data.get("script_path")
    if not isinstance(path,str) or not path: return None
    target=evidence_path(root,path)
    if target.suffix.lower()==".py" and target.is_relative_to((runtime_path(root/"dev/experiments")).resolve()) and target.is_file():
        return target.read_text(encoding="utf-8-sig",errors="replace")

def attach_jobs(root,index,alerts):
    for path in (runtime_path(root/"dev/experiments")).glob("*/jobs/**/payload.json"):
        try:
            payload=json.loads(path.read_text("utf-8-sig"))
            profile=path.relative_to(runtime_path(root/"dev/experiments")).parts[0]
            loop=lookup(index,profile,payload)
            if loop is None: continue
            status_path=path.with_name("status.json")
            status=json.loads(status_path.read_text("utf-8-sig")) if status_path.exists() else {}
            groups={}
            code=local_code(root,payload.get("implementation") or {})
            if code: groups["Code"]=[dict(label="Saved implementation file",text=code)]
            for name in ("stdout","stderr"):
                log=path.with_name(name+".log")
                if log.is_file():
                    text=log.read_text("utf-8",errors="replace").strip()
                    if text: groups.setdefault("Logs",[]).append(dict(label="Standard "+("output" if name=="stdout" else "error"),text=text))
            loop["steps"].append(dict(title=payload.get("proposal_name") or "Experiment job",stage="Job execution",
                date=str(status.get("finished_at") or status.get("started_at") or ""),summary=str(status.get("status") or "Job payload saved").replace("_"," "),groups=groups,source="Local job archive"))
        except (ValueError,OSError,AttributeError):
            alerts.append("Some local job evidence could not be read.")
