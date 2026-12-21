"""Evaluate step — analyse experiment and model results against profile metrics.

Reads:
    state['experiment_results']
    state['models']

Writes:
    state['evaluation_summary']
"""
from __future__ import annotations

import json

from langchain_core.messages import HumanMessage, SystemMessage

from core.graph.nodes.memory import persist_memory_records_for_state
from core.graph.state import ResearchState
from core.graph.nodes.proposal_context import proposal_context
from core.llm.factory import get_llm
from core.utils import extract_json_object
from core.utils.logger import get_logger
from core.utils.profile_loader import get_prompt

log = get_logger(__name__)


def evaluate_node(state: ResearchState, profile: dict) -> dict:
    experiment_results = state.get("experiment_results") or []
    if profile.get("scientific_research"):
        experiment_results = [r for r in experiment_results if r.get("evidence_status") == "complete"]
    models = state.get("models") or []
    direction = state.get("research_direction", "")

    if not experiment_results and not models:
        log.warning("evaluate_node | No results to evaluate")
        return {"evaluation_summary": {}}

    system_prompt = get_prompt(profile, "evaluate")
    llm = get_llm("evaluate", profile)

    evaluation_cfg = profile.get("evaluation") or {}
    primary_metric = evaluation_cfg.get("primary_metric", "")
    thresholds = evaluation_cfg.get("thresholds", {})

    # Build a consolidated results block for the LLM
    from core.graph.director import available_diagnostics, ordered_decision
    route = ordered_decision(state) or {}
    branch = route if route.get("action") == "close_branch" else state.get("closed_branch")
    results_for_llm = []
    executions = []
    model_by_experiment = {m.get("experiment_id"): m for m in models}

    for result in experiment_results:
        entry = {
            "proposal_name": result.get("proposal_name"),
            "experiment_id": result.get("experiment_id"),
            "metrics": result.get("metrics", {}),
            "feature_importance": result.get("feature_importance", {}),
            "mode": result.get("mode", "experiment"),
            "evidence_status": result.get("evidence_status"),
            "evaluation_split": result.get("evaluation_split"),
        }
        cfg = (result.get("provenance") or {}).get("config") or {}
        if cfg.get("protocol"):
            observed = {k: cfg[k] for k in ("protocol", "source_model", "target_model", "trial_name",
                        "trial_index", "parent_trial_id", "diagnostic", "parent_protocol") if k in cfg}
            observed.update(status="completed", synthetic=result.get("synthetic"), closed_branch=branch)
            entry["observed_execution"] = observed
            executions.append(observed)
        model = model_by_experiment.get(result.get("experiment_id"))
        if model:
            entry["model_metrics"] = model.get("metrics", {})
        results_for_llm.append(entry)

    # Also compute best result programmatically for the summary
    best_result = None
    best_value = -float("inf")
    for result in experiment_results:
        metrics = result.get("metrics") or {}
        if primary_metric not in metrics and (profile.get("scientific_research") or result.get("execution_config", {}).get("diagnostic")):
            continue
        value = float(metrics.get(primary_metric, 0.0))
        if value > best_value:
            best_value = value
            best_result = result

    user_content = (
        f"Research direction: {direction}\n\n"
        f"{proposal_context(state, profile)}"
        f"Primary metric: {primary_metric}\n"
        f"Thresholds: {json.dumps(thresholds)}\n\n"
        f"Results:\n{json.dumps(results_for_llm, indent=2, default=str)}"
    )

    log.info(
        "evaluate_node | Evaluating %d results — primary_metric=%r, best=%s",
        len(experiment_results), primary_metric, best_value if best_result else None,
    )

    try:
        resp = llm.invoke([
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_content),
        ])
        analysis = extract_json_object(resp.content)
    except Exception as exc:
        log.error("evaluate_node | LLM analysis failed: %s", exc, exc_info=True)
        analysis = {}

    summary = {
        "best_metric_value": best_value if best_result else None,
        "best_metric_name": primary_metric,
        "best_proposal": best_result.get("proposal_name") if best_result else None,
        "n_experiments": len(experiment_results),
        "llm_analysis": analysis,
    }

    if executions:
        summary["executions"] = executions
    if branch:
        summary["closed_branch"] = branch
        summary["available_diagnostics"] = available_diagnostics(profile, state, branch)
    delta = {"evaluation_summary": summary}
    try:
        persist_memory_records_for_state(profile, {**state, **delta})
    except Exception as exc:
        log.warning("evaluate_node | Memory persistence failed: %s", exc)
        delta["errors"] = (state.get("errors") or []) + [f"evaluate: memory persistence failed: {exc}"]
    return delta
