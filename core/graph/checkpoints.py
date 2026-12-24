"""Run-scoped, checksummed checkpoints with immutable stage evidence and v1 aliases."""
import hashlib
import json
import logging
import re
from pathlib import Path
from uuid import uuid4

from researcher.storage import FileStore


_ID = re.compile(r"[a-f0-9]{32}\Z")
_STAGE = re.compile(r"[a-z0-9_]+\Z")


def begin(state):
    """Every graph invocation gets a new ID; a resumed snapshot retains lineage."""
    run_id = uuid4().hex
    parent = state.get("checkpoint_run_id") or ""
    lineage = state.get("checkpoint_origin_run_id") or parent
    origin = lineage if isinstance(parent, str) and _ID.fullmatch(parent) and isinstance(lineage, str) and _ID.fullmatch(lineage) else run_id
    completed = state.get("resume_completed_stages")
    if not (parent and isinstance(completed, list) and all(isinstance(item, str) for item in completed)):
        completed = []
    visits = state.get("stage_visits")
    if not (parent and isinstance(visits, dict)):
        visits = {}
    return {"checkpoint_run_id": run_id,
            "checkpoint_parent_run_id": parent,
            "checkpoint_origin_run_id": origin,
            "pipeline_outcome": {},
            "completed_stages": list(completed),
            "stage_visits": dict(visits),
            "resume_completed_stages": []}


def _checksum(state):
    return hashlib.sha256(json.dumps({k: v for k, v in state.items() if k != "checkpoint_checksum"},
                                   sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()


def _payload(state, stage, profile):
    payload = json.loads(json.dumps(state, default=str, ensure_ascii=False))
    payload.update(checkpoint_schema=1, checkpoint_stage=stage, checkpoint_profile=profile,
                   checkpoint_attempt_id=uuid4().hex)
    payload["checkpoint_checksum"] = _checksum(payload)
    return payload


def write_explicit(path, stage, profile, state):
    """An explicitly requested output file, with the same verified envelope."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    FileStore.snapshot(path, _payload(state, stage, profile))
    return path


def write(folder, stage, state):
    """Return latest stage path. Never overwrite another run or a legacy checkpoint."""
    if not _STAGE.fullmatch(stage):
        raise ValueError(f"Invalid checkpoint stage: {stage}")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    alias = folder / f"after_{stage}.json"
    run_id = state.get("checkpoint_run_id")
    if not run_id:
        # Explicit legacy helper use is retained; new graph invocations always have an ID.
        if not alias.exists():
            FileStore.snapshot(alias, state)
        return alias
    if not isinstance(run_id, str) or not _ID.fullmatch(run_id):
        raise ValueError("Invalid checkpoint run identity")
    run = folder / "runs" / run_id
    attempts = run / "attempts" / stage
    attempts.mkdir(parents=True, exist_ok=True)
    payload = _payload(state, stage, folder.name)
    dest = attempts / (payload["checkpoint_attempt_id"] + ".json")
    FileStore.snapshot(dest, payload)
    latest = run / f"after_{stage}.json"
    FileStore.snapshot(latest, payload)
    # Link the complete file atomically; no truncation if two runs start together.
    # Existing unscoped checkpoints are not overwritten. A same-run alias can be
    # refreshed safely while the authoritative run-scoped snapshot remains intact.
    owner = folder / ".checkpoint_alias_owner.json"
    try:
        try:
            FileStore.link(latest, owner)
        except FileExistsError:
            pass
        if FileStore.load(owner).get("checkpoint_run_id") != run_id:
            return latest
        try:
            FileStore.link(latest, alias)
        except FileExistsError:
            old = FileStore.load(alias)
            if isinstance(old, dict) and old.get("checkpoint_run_id") == run_id:
                FileStore.snapshot(alias, payload)
    except (OSError, ValueError, AttributeError):
        # The authoritative checkpoint succeeded. Compatibility aliases must not
        # make an otherwise durable run fail on filesystems without hardlinks.
        logging.getLogger(__name__).warning("Checkpoint alias unavailable for %s; use %s", stage, latest)
    return latest


def resolve(folder, stage):
    folder = Path(folder)
    filename = f"after_{stage}.json"
    candidates = list(FileStore.match(folder / "runs", f"*/{filename}"))
    runs = [p for p in FileStore.match(folder / "runs", "*") if p.is_dir()]
    alias = folder / filename
    if len(runs) > 1 or len(candidates) > 1:
        raise ValueError("Ambiguous profile checkpoints; pass --resume-snapshot with an explicit run-scoped file")
    if candidates:
        if alias.exists():
            old = FileStore.load(alias)
            if not isinstance(old, dict) or old.get("checkpoint_run_id") != candidates[0].parent.name:
                raise ValueError("Ambiguous legacy and scoped checkpoints; pass --resume-snapshot with an explicit file")
        return candidates[0]
    if runs and alias.exists():
        raise ValueError("Ambiguous legacy checkpoint and different scoped run; pass an explicit file")
    return alias


def verify(state, profile, path, expected_stage=None):
    scoped_id = next((part.name for part in Path(path).parents if part.parent.name == "runs" and _ID.fullmatch(part.name)), None)
    if scoped_id and state.get("checkpoint_run_id") != scoped_id:
        raise ValueError(f"Checkpoint directory run identity mismatch: {path}")
    markers = {"checkpoint_schema", "checkpoint_checksum", "checkpoint_profile", "checkpoint_stage", "checkpoint_attempt_id"}
    if not markers.intersection(state) and not scoped_id:
        return  # Legacy files remain readable without inventing provenance.
    if type(state.get("checkpoint_schema")) is not int or state.get("checkpoint_schema") != 1 or not _ID.fullmatch(str(state.get("checkpoint_run_id", ""))):
        raise ValueError(f"Unsupported checkpoint schema or run ID: {path}")
    if state.get("checkpoint_profile") != profile:
        raise ValueError(f"Checkpoint profile does not match {profile!r}: {path}")
    for key in ("checkpoint_parent_run_id", "checkpoint_origin_run_id"):
        if key in state and not (isinstance(state[key], str) and ((key == "checkpoint_parent_run_id" and not state[key]) or _ID.fullmatch(state[key]))):
            raise ValueError(f"Invalid checkpoint lineage {key}: {path}")
    if "completed_stages" in state:
        completed = state["completed_stages"]
        if not isinstance(completed, list) or any(not isinstance(item,str) or not _STAGE.fullmatch(item) for item in completed) or len(set(completed)) != len(completed):
            raise ValueError(f"Invalid checkpoint completion ledger: {path}")
    if "stage_visits" in state:
        visits = state["stage_visits"]
        if (not isinstance(visits, dict) or any(not isinstance(k, str) or not _STAGE.fullmatch(k)
                or type(v) is not int or v < 0 for k, v in visits.items())):
            raise ValueError(f"Invalid checkpoint stage visit counts: {path}")
    if "extension_metadata" in state:
        metadata = state["extension_metadata"]
        extensions = state.get("extensions")
        if (not isinstance(metadata, dict) or not isinstance(extensions, dict)
                or any(not isinstance(k, str) or not _STAGE.fullmatch(k) or k not in extensions
                       or not isinstance(v, dict) for k, v in metadata.items())):
            raise ValueError(f"Invalid checkpoint extension metadata: {path}")
        for stage, report in metadata.items():
            count = report.get("attempts")
            reasons = report.get("retry_reasons")
            evidence = report.get("evidence")
            route = report.get("route")
            if (type(count) is not int or not 1 <= count <= 5
                    or not isinstance(reasons, list) or len(reasons) != count - 1
                    or any(not isinstance(v, str) or not v.strip() or len(v) > 256 for v in reasons)
                    or not isinstance(evidence, dict) or not isinstance(extensions[stage], dict)
                    or set(evidence) - extensions[stage].keys()
                    or ("route" in report and (not isinstance(route, str)
                        or (route not in ("$next", "$end") and not _STAGE.fullmatch(route))))):
                raise ValueError(f"Invalid checkpoint extension execution report: {path}")
    if "reproducibility_manifest" in state:
        from researcher.reproducibility import validate_manifest
        validate_manifest(state["reproducibility_manifest"])
    if "trial_reproducibility" in state:
        from core.graph.reproducibility import validate_trial_ledger
        validate_trial_ledger(state["trial_reproducibility"], state.get("experiment_results") or [])
    if state.get("checkpoint_checksum") != _checksum(state):
        raise ValueError(f"Checkpoint checksum mismatch: {path}")
    file = Path(path)
    actual = state.get("checkpoint_stage")
    if file.stem.startswith("after_") and file.stem[6:] != actual:
        raise ValueError(f"Checkpoint filename stage mismatch: {path}")
    if file.parent.parent.name == "attempts" and (file.parent.name != actual or file.stem != state.get("checkpoint_attempt_id")):
        raise ValueError(f"Checkpoint attempt identity mismatch: {path}")
    if expected_stage is not None and actual != expected_stage:
        raise ValueError(f"Checkpoint stage does not match {expected_stage!r}: {path}")
