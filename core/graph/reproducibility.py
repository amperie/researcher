"""Graph-specific capture and binding of dependency-free reproducibility manifests."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

from researcher.reproducibility import (
    capture_manifest, file_evidence, known, provider_evidence, refresh_manifest,
    resume_manifest, trial_manifest, unknown, validate_manifest, complete_manifest, configuration_digest,
)
from researcher.storage import FileStore


def _providers(profile: dict[str, Any]) -> dict:
    providers = {}
    adapter = profile.get("experiment_adapter")
    references = {}
    if isinstance(adapter, dict) and adapter.get("manifest"):
        references["experiment_adapter"] = adapter["manifest"]
    elif isinstance(adapter, str) and all(p.isidentifier() for p in adapter.split(".")):
        candidate = Path.cwd().joinpath(*adapter.split(".")).with_suffix(".py")
        providers["experiment_adapter"] = known({
            "local_module_source": file_evidence(candidate),
            "remote_worker_source": unknown("worker implementation not independently observed"),
        })
    # Profile extension declarations are explicit paths; no discovery/import.
    declarations = (profile.get("pipeline") or {}).get("extensions", {})
    if isinstance(declarations, dict):
        for name, declaration in declarations.items():
            if isinstance(declaration, dict) and declaration.get("manifest"):
                references[f"stage:{name}"] = declaration["manifest"]
    for name, path in references.items():
        try:
            path = Path(path).resolve()
            spec = FileStore.load(path)
            providers[name] = provider_evidence(spec, path.parent) if isinstance(spec, dict) else unknown("provider manifest invalid")
        except (OSError, ValueError, TypeError):
            providers[name] = unknown("provider manifest unavailable")
    return providers


def prepare_graph_manifest(profile: dict[str, Any], state: dict[str, Any]) -> dict:
    """Capture and validate relevant current inputs before graph/provider effects."""
    policy = profile.get("reproducibility_policy", "annotate")
    root = Path.cwd()
    current = capture_manifest(
        scope="graph_run", config={"profile": profile, "direction": state.get("research_direction")},
        root=root, providers=_providers(profile), state={**profile, **state},
        protocol=profile.get("evaluation"), remote=isinstance(profile.get("experiment_adapter"), dict),
    )
    parent = bool(state.get("checkpoint_run_id") or state.get("checkpoint_schema") or state.get("checkpoint_stage"))
    previous = state.get("reproducibility_manifest") if parent else None
    return resume_manifest(current, previous, policy=policy, legacy=parent and previous is None)


def _trial_identity(raw: dict, index: int) -> str:
    exp = raw.get("experiment_id")
    proposal = raw.get("proposal_name")
    return configuration_digest([exp, proposal, index if not (exp or proposal) else None])


def validate_trial_ledger(ledger: Any, results: list | None = None) -> None:
    if not isinstance(ledger, list):
        raise ValueError("Invalid framework trial reproducibility ledger")
    indexes = set()
    for entry in ledger:
        if (not isinstance(entry, dict) or type(entry.get("index")) is not int or entry["index"] < 0
                or entry["index"] in indexes
                or any(not isinstance(entry.get(k), str) or len(entry[k]) != 64
                       or any(c not in "0123456789abcdef" for c in entry[k])
                       for k in ("identity_hash", "observation_hash"))):
            raise ValueError("Invalid framework trial reproducibility entry")
        indexes.add(entry["index"])
        validate_manifest(entry.get("manifest"))
        if entry["manifest"]["scope"] != "trial":
            raise ValueError("Invalid framework trial reproducibility scope")
        if results is not None and (entry["index"] >= len(results) or
            not isinstance(results[entry["index"]], dict) or
            _trial_identity(results[entry["index"]], entry["index"]) != entry["identity_hash"]):
            raise ValueError("Trial reproducibility ledger does not match the result identity")


def bind_stage_manifest(manifest: dict, state: dict, delta: dict, *,
                        previous_ledger: list | None = None, new_trials: bool = False,
                        legacy_trials: bool = False, profile: dict | None = None) -> dict:
    """Bind a parallel ledger without mutating legacy provider result objects."""
    merged = {**state, **delta}
    refreshed = refresh_manifest(manifest, {**(profile or {}), **merged}, root=Path.cwd())
    result = {"reproducibility_manifest": refreshed}
    raw_results = merged.get("experiment_results")
    if isinstance(raw_results, list):
        records = []
        prior = {}
        ledger = previous_ledger if previous_ledger is not None else state.get("trial_reproducibility") or []
        validate_trial_ledger(ledger)
        for old in ledger:
            prior.setdefault(old["identity_hash"], []).append(old)
        for index, raw in enumerate(raw_results):
            if not isinstance(raw, dict):
                continue
            identity = _trial_identity(raw, index)
            observation = configuration_digest({k: raw.get(k) for k in
                ("metrics", "artifact_records", "dataset", "model", "script_path", "provenance")})
            old = prior[identity].pop(0) if prior.get(identity) else None
            stable_identity = bool(raw.get("experiment_id") or raw.get("proposal_name"))
            if old and not new_trials and (stable_identity or old["observation_hash"] == observation):
                trial = deepcopy(old["manifest"])
            else:
                trial = trial_manifest(manifest, raw, root=Path.cwd())
                if legacy_trials:
                    # Present-day observations cannot be ascribed to a trial
                    # already executed in an old checkpoint.
                    trial["observed_on_resume"] = deepcopy(trial["inputs"])
                    trial["resume"]["classification"] = "legacy_incomplete"
                    trial["inputs"] = {k: unknown("historic trial input was not captured") for k in trial["inputs"]}
                    trial = complete_manifest(trial)
            records.append({"index": index, "identity_hash": identity,
                            "observation_hash": observation, "manifest": trial})
        result["trial_reproducibility"] = records
    return result
