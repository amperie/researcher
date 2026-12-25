"""LangGraph pipeline builder.

Reads the step list from a research profile and assembles a linear StateGraph.
Each step is wrapped so it receives both state and the loaded profile dict.
"""
from __future__ import annotations

from researcher.storage import FileStore
from researcher.events import span
from copy import deepcopy
import functools
import json
from uuid import uuid4
from typing import Callable

from langgraph.graph import StateGraph, END

from configs.config import dev_path
from core.graph.nodes import STEP_REGISTRY
from core.graph.state import ResearchState
from core.graph.metrics import failed_evidence
from core.graph import checkpoints
from core.graph.stages import StageRegistry
from core.graph.reproducibility import prepare_graph_manifest, bind_stage_manifest
from core.utils.logger import get_logger
from core.utils import terminal_progress

log = get_logger(__name__)


def _canonical_step_name(node_name: str) -> str:
    raw = str(node_name or "").strip().lower()
    if not raw:
        return "unknown"
    return raw.replace(" ", "_").replace("-", "_")


def _wrap_node(fn: Callable, profile: dict, step_name: str | None = None, *, custom=False) -> Callable:
    """Wrap a node function to inject the profile dict as a second argument."""
    step_name = step_name or _canonical_step_name(getattr(fn, "__name__", "unknown"))

    @functools.wraps(fn)
    def wrapper(state: ResearchState) -> dict:
        terminal_progress.start_stage(step_name)
        protected_keys = ("checkpoint_run_id", "checkpoint_parent_run_id", "checkpoint_origin_run_id", "checkpoint_stage_attempt_id",
                          "completed_stages", "resume_completed_stages", "pipeline_outcome", "extensions",
                          "extension_metadata", "stage_visits", "reproducibility_manifest", "trial_reproducibility")
        protected = {k:deepcopy(state[k]) for k in protected_keys if k in state}
        try:
            attempt_id = uuid4().hex
            trial = state.get("trial_context") or {}
            with span("graph.stage", campaign_id=state.get("campaign_id") or state.get("root_run_family_id"),
                      run_id=state.get("checkpoint_run_id"), stage=step_name,
                      trial_id=trial.get("id") if isinstance(trial, dict) else None, attempt_id=attempt_id) as operation:
                delta = execute(state, attempt_id)
                outcome = delta.get("pipeline_outcome", {})
                status = outcome.get("status", "completed")
                if outcome.get("actual_action") in ("retry", "retry_implementation"):
                    status = "retrying"
                elif status == "running":
                    status = "completed"
                operation.complete(status)
                return delta
        except Exception as exc:
            for key in protected_keys:
                if key in protected:
                    state[key] = protected[key]
                else:
                    state.pop(key,None)
            from core.graph.history import record
            record(dev_path("state",str(profile.get("name") or state.get("profile_name") or "default")),
                   step_name,state,error=type(exc).__name__)
            raise

    def execute(state, attempt_id):
        stage_label = step_name
        owned = {k: deepcopy(state[k])
                 for k in ("checkpoint_run_id", "checkpoint_parent_run_id", "checkpoint_origin_run_id",
                           "completed_stages", "resume_completed_stages", "reproducibility_manifest", "trial_reproducibility") if k in state}
        prior_ledger = deepcopy(state.get("trial_reproducibility") or [])
        prior_outcome = deepcopy(state.get("pipeline_outcome") or {})
        owned_extensions = {k: deepcopy(state[k]) for k in ("extensions", "extension_metadata") if k in state}
        visits = dict(state.get("stage_visits") or {})
        # Older verified snapshots lacked a framework counter. Retain their
        # existing planning/recovery budget where that can be determined.
        previous_visits = visits.get(step_name)
        if previous_visits is None:
            previous_visits = (1 if step_name == "implement" and state.get("implementation_retry") else 0)
            if step_name == "plan_implementation" and type(state.get("planning_attempt")) is int:
                previous_visits = max(previous_visits, state["planning_attempt"])
        visits[step_name] = previous_visits + 1
        owned["stage_visits"] = visits
        if owned:
            owned["checkpoint_stage_attempt_id"] = attempt_id
        if not custom and profile.get("scientific_research") and state.get("scientific_state"):
            from core.plugins.loader import load_adapter
            provider = load_adapter(profile)
            delta = provider.stage_override(step_name, state, profile)
            if delta is None:
                delta = fn(state, provider.enrich_profile(profile, state))
            else:
                stage_label = step_name + " (supervisor-routed)"
        else:
            delta = fn(state, profile)
        delta = {**(delta or {})}
        for key in ("extensions", "extension_metadata"):
            if key in owned_extensions:
                state[key] = owned_extensions[key]
            else:
                state.pop(key, None)
            if not custom:
                delta.pop(key, None)
        state["pipeline_outcome"] = prior_outcome
        state.update(deepcopy(owned))
        delta.update(deepcopy(owned))
        for key in ("reproducibility_manifest", "trial_reproducibility"):
            if key not in owned:
                state.pop(key, None)
                delta.pop(key, None)
        if "reproducibility_manifest" in owned:
            binding = bind_stage_manifest(
                owned["reproducibility_manifest"], state, delta, previous_ledger=prior_ledger, profile=profile,
                new_trials=("experiment_results" in delta and step_name in {"run_experiment", "execute_experiment"}),
            )
            delta.update(binding)
            owned["reproducibility_manifest"] = binding["reproducibility_manifest"]
            if "trial_reproducibility" in binding:
                owned["trial_reproducibility"] = binding["trial_reproducibility"]
        else:
            for key in ("reproducibility_manifest", "trial_reproducibility"):
                delta.pop(key, None)
                state.pop(key, None)
        merged_state = {**state, **delta}
        route = _guard_stage_route(profile, step_name, merged_state, visits[step_name])
        if route and route["actual_action"] == "stop" and route["recommended_action"] != "stop":
            # Preserve the recommendation in observational metadata, but publish
            # the guard's stop decision for legacy consumers and the director.
            if step_name == "implement":
                delta["implementation_decision"] = {"action": "stop", "reason": route["route_reason"]}
            elif step_name == "plan_implementation":
                delta["planning_error"] = route["route_reason"]
            merged_state.update(delta)
        outcome = _stage_outcome(profile, step_name, merged_state, state, route=route)
        completed = list(owned.get("completed_stages") or [])
        actual = (route or {}).get("actual_action")
        if outcome["status"] in ("running","completed") and actual not in ("stop", "retry", "retry_implementation"):
            if step_name not in completed:
                completed.append(step_name)
        elif step_name in completed:
            completed.remove(step_name)
        # A declared early stop is a completed custom stage, not a completed
        # pipeline. Keep its verified outputs/ledger while ending the workflow.
        if custom and (merged_state.get("extension_metadata") or {}).get(step_name, {}).get("route") == "$end":
            if outcome["status"] in ("running", "completed"):
                outcome.update(status="stopped", reason="Declared custom stage transition ended the workflow")
        delta = {**(delta or {}), "pipeline_outcome": outcome, "completed_stages": completed}
        merged_state.update(delta)
        if profile.get("scientific_research") and merged_state.get("scientific_state"):
            # Preserve the actual completed stage before attempting remote state persistence.
            _write_state_snapshot(str(profile.get("name") or "default"), step_name, {**merged_state,
                "pipeline_outcome": {**outcome, "status":"partial", "reason":"Provider snapshot pending"},
                "completed_stages": list(owned.get("completed_stages") or [])})
            from core.plugins.loader import load_adapter
            save_snapshot = load_adapter(profile).save_snapshot
            callback_state = {**merged_state, **{k: deepcopy(merged_state[k]) for k in
                              ("extensions", "extension_metadata", "stage_visits", "completed_stages", "pipeline_outcome",
                               "reproducibility_manifest", "trial_reproducibility")
                              if k in merged_state}}
            delta = {**(delta or {}), "scientific_state": save_snapshot(profile, callback_state, stage_label)}
            delta.update({k: deepcopy(v) for k,v in owned.items() if k != "completed_stages"})
            delta.update(completed_stages=list(completed), pipeline_outcome=dict(outcome))
            merged_state.update(delta)
        _write_state_snapshot(str(profile.get("name") or state.get("profile_name") or "default"), step_name, merged_state)
        from core.graph.history import record
        record(dev_path("state", str(profile.get("name") or state.get("profile_name") or "default")), step_name, merged_state, delta)
        progress_status = ("retrying" if actual in ("retry", "retry_implementation") else
                           outcome["status"] if outcome["status"] in ("partial", "stopped") else "done")
        terminal_progress.finish_stage(step_name, status=progress_status)
        return delta
    return wrapper


def _stage_outcome(profile, step, state, previous, *, route=None):
    """Report what actually ran; a returned patch is not proof of scientific success."""
    steps = (profile.get("pipeline") or {}).get("steps") or []
    prior = previous.get("pipeline_outcome") or {}
    status = "completed" if steps and step == steps[-1] else "running"
    reason = None
    if route and route["actual_action"] == "stop":
        status, reason = "stopped", route.get("route_reason") or "Continuation denied"
    elif route and route["actual_action"] in ("retry", "retry_implementation"):
        # Pending an approved retry, the stage is not finished, nor has its
        # missing evidence yet exhausted the framework's attempt budget.
        status = "partial" if prior.get("status") == "partial" else "running"
        reason = prior.get("reason") if status == "partial" else route.get("route_reason")
    elif step == "plan_implementation" and _planning_route(state) == "stop":
        status, reason = "stopped", state.get("planning_error") or "No executable implementation plan"
    elif step == "implement" and (state.get("implementation_decision") or {}).get("action") == "stop":
        status, reason = "stopped", (state.get("implementation_decision") or {}).get("reason") or "Implementation stopped"
    elif step in ("run_experiment", "execute_experiment") and (not state.get("experiment_results") or any(failed_evidence(r) for r in state["experiment_results"])):
        status, reason = "partial", "Experiment evidence is incomplete"
    elif step == "validate" and (not state.get("validation_results") or any(r.get("passed") is not True for r in state["validation_results"])):
        status, reason = "partial", "Validation not verified"
    elif step == "check_experiment_jobs" and (not state.get("experiment_jobs") or any(j.get("status") != "succeeded" for j in state["experiment_jobs"])):
        status, reason = "partial", "Experiment jobs not all successful"
    elif step == "evaluate" and (not state.get("evaluation_summary") or state["evaluation_summary"].get("metric_comparison", {}).get("status") in ("no_valid_results", "incomparable")):
        status, reason = "partial", "No comparable metric evidence"
    elif step in {"implement", "prepare_experiment", "create_dataset", "store_results"} and not state.get({"implement":"implementations", "prepare_experiment":"experiment_artifacts", "create_dataset":"datasets", "store_results":"stored_result_ids"}[step]):
        status, reason = "partial", "Stage returned no evidence"
    elif state.get("errors") or prior.get("status") == "partial":
        status, reason = "partial", prior.get("reason") or "One or more stages reported errors"
    return {"status": status, "last_stage": step, "reason": reason, **(route or {})}


def _write_state_snapshot(profile_name: str, node_name: str, state: dict) -> None:
    step_name = _canonical_step_name(node_name)
    serialisable: dict = {}
    for key, value in state.items():
        try:
            json.dumps(value, default=str)
            serialisable[key] = value
        except Exception:
            log.debug("builder | Skipping non-serialisable key %r for snapshot %s", key, step_name)
    checkpoints.write(dev_path("state", profile_name), step_name, serialisable)


def pipeline_steps(profile: dict) -> list[str]:
    """Return the validated linear step list for the given profile."""
    return list(StageRegistry(profile, STEP_REGISTRY).steps)


def _planning_route(state):
    if state.get("scientific_state") and state.get("research_mode") in {"diagnostic", "analysis", "validation", "replication"}:
        return "ready"
    if state.get("implementation_plans") and not state.get("planning_error"):
        return "ready"
    attempt = state.get("planning_attempt", 0)
    if state.get("proposals") and type(attempt) is int and 0 < attempt < 3:
        return "retry"
    return "stop"


def _guard_stage_route(profile, step, state, visits):
    """A provider recommendation cannot renew the framework's retry budget."""
    steps = (profile.get("pipeline") or {}).get("steps") or []
    final = bool(steps and steps[-1] == step)
    if step == "plan_implementation":
        recommended = _planning_route(state)
        action = recommended
        reason = state.get("planning_error") or ("No executable implementation plan" if action == "stop" else None)
        if action == "retry" and (visits >= 3 or final):
            action, reason = "stop", "Planning retry budget or continuation exhausted"
    elif step == "implement" and profile.get("director", {}).get("enabled"):
        decision = state.get("implementation_decision") or {}
        recommended = decision.get("action", "ready") if isinstance(decision, dict) else None
        reason = decision.get("reason") if isinstance(decision, dict) else None
        action = recommended if recommended in ("ready", "retry_implementation", "stop") else "stop"
        if action == "retry_implementation" and (visits >= 2 or final or not state.get("implementation_plans")):
            action, reason = "stop", "Implementation retry budget or prerequisites exhausted"
        if action == "stop" and not reason:
            reason = "Invalid or rejected implementation continuation"
    else:
        return None
    return {"recommended_action": recommended if isinstance(recommended, str) else None,
            "actual_action": action, "route_reason": reason if isinstance(reason, str) else None}


def _guarded_route(state):
    return state["pipeline_outcome"]["actual_action"]


def _unresolved_resume_outcome(all_steps, entry, state):
    """Carry partial evidence only when the failed stage will not be rerun.

    Visiting a downstream persistence stage cannot repair an earlier failed
    experiment or validation. A deliberate replay at/before the earliest
    incomplete attempted stage can recompute the outcome normally. Known
    forward-skipped stages do not count as failures.
    """
    prior = state.get("pipeline_outcome") or {}
    if prior.get("status") != "partial" or not state.get("checkpoint_run_id"):
        return {}
    completed = set(state.get("resume_completed_stages") or state.get("completed_stages") or [])
    visits = state.get("stage_visits") or {}
    attempted = [name for name in all_steps if visits.get(name, 0) and name not in completed]
    if not attempted and prior.get("last_stage") in all_steps:
        # Older checkpoints may lack visit counters. Be conservative with
        # a known partial ledger rather than advertise unverified success.
        last = all_steps.index(prior["last_stage"])
        attempted = [name for name in all_steps[:last + 1] if name not in completed]
    earliest = min((all_steps.index(name) for name in attempted), default=0)
    if all_steps.index(entry) > earliest:
        return {"status": "partial", "last_stage": prior.get("last_stage"),
                "reason": prior.get("reason") or "An earlier stage has incomplete evidence"}
    return {}


def build_graph(profile: dict, *, start_node: str | None = None, resume_state: dict | None = None):
    """Build and compile a LangGraph StateGraph from the profile's step list.

    Args:
        profile: Loaded research profile dict (from utils.profile_loader.load_profile).

    Returns:
        Compiled LangGraph that accepts a ResearchState dict and returns one.

    Raises:
        ValueError: If a step name in the profile is not in STEP_REGISTRY.
    """
    registry = StageRegistry(profile, STEP_REGISTRY)
    steps = list(registry.steps)
    if start_node:
        if start_node not in steps:
            raise ValueError(
                f"Start node {start_node!r} is not in profile {profile.get('name')!r} pipeline: {steps}"
            )
        steps = steps[steps.index(start_node):]
    if resume_state is not None:
        registry.validate_resume(steps[0], resume_state)
        # Compatibility validation precedes the scientific begin_loop callback.
        prepare_graph_manifest(profile, resume_state)

    log.info("builder | Assembling pipeline for profile=%r — steps=%s", profile.get("name"), steps)

    graph = StateGraph(ResearchState)

    # Add all nodes
    for step_name in steps:
        node_fn = registry.node(step_name, journal_folder=dev_path("state", str(profile.get("name") or "default")))
        wrapped = _wrap_node(node_fn, profile, step_name, custom=step_name in registry.definitions)
        graph.add_node(step_name, wrapped)
        log.debug("builder | Added node: %s", step_name)

    # Wire linear edges
    def begin_run(state):
        registry.validate_resume(steps[0], state)
        update = checkpoints.begin(state)
        update["pipeline_outcome"] = _unresolved_resume_outcome(list(registry.steps), steps[0], state)
        # Recheck the actual invocation, even if the compiled graph was
        # preflighted with a different state (or begin_loop changed inputs).
        manifest = prepare_graph_manifest(profile, state)
        manifest["identity"] = {"run_id": update["checkpoint_run_id"],
                                "origin_run_id": update["checkpoint_origin_run_id"],
                                "parent_run_id": update["checkpoint_parent_run_id"]}
        # Only verified prior graph manifests are used for existing trial
        # provenance. Legacy/incomplete records receive explicit new metadata.
        previous = (state.get("trial_reproducibility") or []) if state.get("reproducibility_manifest") and state.get("checkpoint_schema") == 1 else []
        update.update(bind_stage_manifest(
            manifest, state, {}, previous_ledger=previous, profile=profile,
            legacy_trials=bool(state.get("checkpoint_run_id") or state.get("checkpoint_schema") or state.get("checkpoint_stage"))
                          and not previous,
        ))
        if registry.definitions:
            _write_state_snapshot(str(profile.get("name") or state.get("profile_name") or "default"),
                                  "run_start", {**state, **update})
        return update

    graph.add_node("researcher_begin_run", begin_run)
    graph.set_entry_point("researcher_begin_run")
    graph.add_edge("researcher_begin_run", steps[0])
    for i, step in enumerate(steps):
        definition = registry.definitions.get(step)
        if definition and definition.transition:
            graph.add_conditional_edges(step,
                lambda state, name=step: state["extension_metadata"][name]["route"],
                {label: target if target is not None else END for label, target in registry.targets(step).items()})
        elif i == len(steps) - 1:
            graph.add_edge(step, END)
        elif step == "implement" and profile.get("director", {}).get("enabled"):
            graph.add_conditional_edges(step, _guarded_route, {
                "retry_implementation": step, "ready": steps[i + 1], "stop": END,
            })
        elif step == "plan_implementation":
            graph.add_conditional_edges(step, _guarded_route, {
                "retry": step, "ready": steps[i + 1], "stop": END,
            })
        else:
            graph.add_edge(step, steps[i + 1])

    compiled = graph.compile()
    log.info("builder | Pipeline compiled — %d steps", len(steps))
    return compiled
