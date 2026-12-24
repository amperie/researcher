"""LangGraph pipeline builder.

Reads the step list from a research profile and assembles a linear StateGraph.
Each step is wrapped so it receives both state and the loaded profile dict.
"""
from __future__ import annotations

from researcher.storage import FileStore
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
                          "completed_stages", "resume_completed_stages", "pipeline_outcome", "extensions")
        protected = {k:deepcopy(state[k]) for k in protected_keys if k in state}
        try:
            return execute(state)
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

    def execute(state):
        stage_label = step_name
        owned = {k: list(state[k]) if isinstance(state[k], list) else state[k]
                 for k in ("checkpoint_run_id", "checkpoint_parent_run_id", "checkpoint_origin_run_id", "completed_stages", "resume_completed_stages") if k in state}
        prior_outcome = deepcopy(state.get("pipeline_outcome") or {})
        prior_extensions = deepcopy(state.get("extensions")) if "extensions" in state else None
        had_extensions = "extensions" in state
        if owned:
            owned["checkpoint_stage_attempt_id"] = uuid4().hex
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
        if had_extensions:
            state["extensions"] = prior_extensions
        else:
            state.pop("extensions", None)
        if not custom:
            delta.pop("extensions", None)
        state["pipeline_outcome"] = prior_outcome
        state.update({k:list(v) if isinstance(v,list) else v for k,v in owned.items()})
        delta.update({k:list(v) if isinstance(v,list) else v for k,v in owned.items()})
        merged_state = {**state, **delta}
        outcome = _stage_outcome(profile, step_name, merged_state, state)
        completed = list(owned.get("completed_stages") or [])
        if outcome["status"] in ("running","completed") and step_name not in completed:
            completed.append(step_name)
        delta = {**(delta or {}), "pipeline_outcome": outcome, "completed_stages": completed}
        merged_state.update(delta)
        if profile.get("scientific_research") and merged_state.get("scientific_state"):
            # Preserve the actual completed stage before attempting remote state persistence.
            _write_state_snapshot(str(profile.get("name") or "default"), step_name, {**merged_state,
                "pipeline_outcome": {**outcome, "status":"partial", "reason":"Provider snapshot pending"},
                "completed_stages": list(owned.get("completed_stages") or [])})
            from core.plugins.loader import load_adapter
            save_snapshot = load_adapter(profile).save_snapshot
            delta = {**(delta or {}), "scientific_state": save_snapshot(profile, {**merged_state, "completed_stages": list(completed), "pipeline_outcome": dict(outcome), **({"extensions": deepcopy(merged_state["extensions"])} if "extensions" in merged_state else {})}, stage_label)}
            delta.update({k:list(v) if isinstance(v,list) else v for k,v in owned.items() if k != "completed_stages"})
            delta.update(completed_stages=list(completed), pipeline_outcome=dict(outcome))
            merged_state.update(delta)
        _write_state_snapshot(str(profile.get("name") or state.get("profile_name") or "default"), step_name, merged_state)
        from core.graph.history import record
        record(dev_path("state", str(profile.get("name") or state.get("profile_name") or "default")), step_name, merged_state, delta)
        terminal_progress.finish_stage(step_name, status=outcome["status"] if outcome["status"] in ("partial", "stopped") else "done")
        return delta
    return wrapper


def _stage_outcome(profile, step, state, previous):
    """Report what actually ran; a returned patch is not proof of scientific success."""
    steps = (profile.get("pipeline") or {}).get("steps") or []
    prior = previous.get("pipeline_outcome") or {}
    status = "completed" if steps and step == steps[-1] else "running"
    reason = None
    if step == "plan_implementation" and _planning_route(state) == "stop":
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
    return {"status": status, "last_stage": step, "reason": reason}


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
    if state.get("proposals") and 0 < state.get("planning_attempt", 0) < 3:
        return "retry"
    return "stop"


def build_graph(profile: dict, *, start_node: str | None = None):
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
        update = checkpoints.begin(state)
        if registry.definitions:
            _write_state_snapshot(str(profile.get("name") or state.get("profile_name") or "default"),
                                  "run_start", {**state, **update})
        return update

    graph.add_node("researcher_begin_run", begin_run)
    graph.set_entry_point("researcher_begin_run")
    graph.add_edge("researcher_begin_run", steps[0])
    for i in range(len(steps) - 1):
        if steps[i] == "implement" and profile.get("director", {}).get("enabled"):
            graph.add_conditional_edges(steps[i], lambda state: (
                state.get("implementation_decision") or {}).get("action", "ready"), {
                "retry_implementation": steps[i], "ready": steps[i + 1], "stop": END,
            })
        elif steps[i] == "plan_implementation":
            graph.add_conditional_edges(steps[i], _planning_route, {
                "retry": steps[i], "ready": steps[i + 1], "stop": END,
            })
        else:
            graph.add_edge(steps[i], steps[i + 1])
    graph.add_edge(steps[-1], END)

    compiled = graph.compile()
    log.info("builder | Pipeline compiled — %d steps", len(steps))
    return compiled
