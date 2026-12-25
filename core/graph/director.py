"""Choose one bounded follow-up and carry only its prerequisites into a fresh graph."""
from researcher.storage import FileStore
import hashlib
import json
import logging
import math
from pathlib import Path
from uuid import uuid4

from core.llm.factory import get_llm
from core.graph.metrics import failed_evidence, finite_number
from core.utils import extract_json_object

log = logging.getLogger(__name__)

# Both validation routes re-enter the adapter's full check, fit and test sequence.
ENTRY = {"research": "research", "ideate": "ideate", "redesign": "propose_experiments",
         "code": "implement", "tune": "prepare_experiment", "validate": "prepare_experiment"}
RESEARCH = ("research_artifacts", "research_papers", "research_summary", "paper_digests")


def stop(reason):
    return {"action": "stop", "reason": reason}


def ordered_decision(state):
    """Resolve a declared prerequisite before considering discretionary follow-ups."""
    trial = state.get("trial_context") or {}
    plan = trial.get("trials")
    if not plan:
        return None
    index = trial.get("index")
    if type(index) is not int or not 0 <= index < len(plan):
        return stop("Invalid ordered trial index")
    results = state.get("experiment_results") or []
    if trial.get("failure"):
        if results or not trial.get("id") or not 0 <= index < len(plan) or trial.get("name") != plan[index].get("name"):
            return stop("Conflicting evidence for failed ordered trial")
        return {"action": "recover"}
    if not trial.get("id") or len(results) != 1 or failed_evidence(results[0]) or results[0].get("experiment_id") != trial["id"]:
        return stop("Ordered trial missing its own verified result")
    gate = plan[index].get("gate")
    raw_metrics = results[0].get("metrics")
    value = raw_metrics.get(gate) if isinstance(raw_metrics, dict) else None
    if gate and finite_number(value) not in (0, 1):
        return stop(f"Missing or invalid gate: {gate}")
    if gate and value == 0:
        return {"action": "close_branch", "gate": gate, "parent_id": trial["id"]}
    if index + 1 == len(plan):
        return None
    return dict(action="advance", direction=plan[index + 1]["name"], changes={},
                reason=f"Completed {plan[index]['name']} with all prerequisites satisfied")


def available_diagnostics(profile, state, branch):
    done = {row.get("diagnostic") for row in state.get("director_history", [])}
    choices = profile["director"].get("diagnostics", {}).get(branch["gate"], {})
    return {key: desc for key, desc in choices.items() if key not in done}


def timeout_decision(profile, phase, retries, timeout):
    """Infrastructure retries stay inside the current reservation and never advance a gate."""
    policy = profile.get("director") or {}
    if (phase == "fit" and policy.get("enabled")
            and retries < min(1, int(policy.get("fit_timeout_retries", 0)))):
        return dict(action="resume_fit", timeout=timeout * 2,
                    reason="Fit timeout. Resume verified progress with a longer process limit.")
    return stop(f"{phase} timeout: recovery budget exhausted")


def implementation_decision(state, failure):
    if state.get("implementation_retry") or not state.get("implementation_plans"):
        return stop(f"Implementation recovery exhausted: {failure}")
    return dict(action="retry_implementation", reason=f"Reuse validated plan and completed methods: {failure}")


def decide(profile, state):
    """Approve one explicit follow-up; never return an unavailable entry route."""
    decision = _recommend(profile, state)
    if decision.get("action") == "stop":
        return decision
    action = decision.get("action")
    target = {
        **ENTRY, "advance": "prepare_experiment", "diagnose": "execute_experiment",
    }.get(action)
    steps = (profile.get("pipeline") or {}).get("steps")
    if not target or (steps is not None and target not in steps):
        return {**stop("Director continuation route unavailable in the configured pipeline"),
                "recommended_action": action, "actual_action": "stop"}
    return {**decision, "actual_action": action, "entry_stage": target}


def _recommend(profile, state):
    """Provider recommendations are translated to deterministic policy decisions."""
    if state.get("implementation_decision"):
        decision = state["implementation_decision"]
        if isinstance(decision, dict) and decision.get("action") == "stop":
            return decision
        return {**stop("Implementation retry must complete within the current graph"),
                "recommended_action": decision.get("action") if isinstance(decision, dict) else None,
                "actual_action": "stop"}
    if state.get("planning_error"):
        return stop(f"Planning retries exhausted: {state['planning_error']}")
    recovery = (state.get("trial_context") or {}).get("timeout_decision")
    if recovery and recovery["action"] == "stop":
        return recovery
    ordered = ordered_decision(state)
    if ordered and ordered["action"] == "recover":
        trial = state["trial_context"]
        name = trial["name"]
        repaired = any(r.get("repair_of") == name for r in state.get("director_history", []))
        if repaired:
            if not state.get("research_summary") or "ideate" not in profile.get("pipeline", {}).get("steps", []):
                return stop("Repair exhausted and no independent ideation route is available")
            return dict(action="ideate", direction=f"Develop an independent alternative to {name}. "
                        "Do not repeat the failed trial or assume any result from it.",
                        reason=f"Closed {name} after a failed repair. No dependent trial may advance.",
                        changes={}, abandoned_trial=trial["id"])
        if "implement" not in profile.get("pipeline", {}).get("steps", []):
            return stop("No implementation repair route is configured")
        direction = f"Repair {name} using the saved failure. Preserve the trial and all declared parameters."
        decision = validate_decision(profile, state, dict(action="code", direction=direction,
            reason="Ordered trial failed before producing a verified result. Repair once at the same index."))
        if decision["action"] == "code":
            decision["repair_of"] = name
        return decision
    if ordered and ordered["action"] != "close_branch":
        return ordered
    branch = ordered or state.get("closed_branch")
    policy = profile["director"]
    trial = state.get("trial_context") or {}
    results = state.get("experiment_results") or []
    raw_metrics = results[0].get("metrics") if results and not failed_evidence(results[0]) else {}
    metrics = {k: v for k, v in raw_metrics.items() if finite_number(v, legacy=True) is not None} if isinstance(raw_metrics, dict) else {}
    if len(results) > 1:
        return stop("Ambiguous trial lineage")
    comparison = (state.get("evaluation_summary") or {}).get("metric_comparison", {})
    if not branch and comparison.get("status") in ("no_valid_results", "incomparable") and not trial.get("failure"):
        return stop("No comparable metric evidence to act on")
    if not metrics and not trial.get("failure"):
        return stop("No trial evidence to act on")
    if policy.get("stop_metric") and finite_number(metrics.get(policy["stop_metric"])) == 1:
        return stop(f"Stop criterion met: {policy['stop_metric']}")
    options = {}
    if branch:
        options = available_diagnostics(profile, state, branch)
        if not options:
            return stop(f"Branch closed: {branch['gate']}. No unused independent diagnostics available.")
    evidence = {
        "closed_branch": branch, "available_diagnostics": options,
        "observed_execution": (state.get("evaluation_summary") or {}).get("executions"),
        "objective": state.get("root_research_direction"),
        "proposal": state.get("proposals", [])[:1],
        "reviewed_ideas": state.get("refined_ideas", []),
        "research_summary": str(state.get("research_summary") or "")[:1600],
        "direction": state.get("research_direction"),
        "metrics": metrics, "parameters": trial.get("parameters"),
        "trial_name": trial.get("name"), "trial_index": trial.get("index"),
        "failure": trial.get("failure"), "evaluation": state.get("evaluation_summary"),
        "suggestions": state.get("next_steps"), "history": state.get("director_history", []),
        "allowed_parameters": policy.get("parameters", {}),
    }
    try:
        instructions = policy["instructions"]
        if branch:
            instructions += (" The failed branch is closed. Choose an unused independent diagnostic "
                             "when informative, or stop the campaign with a specific reason. "
                             'Return {"action":"diagnose","diagnostic":"key","reason":"..."} or '
                             '{"action":"stop","reason":"..."}. Do not repeat a closed branch.')
        model = get_llm("director", profile)
        for attempt in range(2):
            response = model.invoke([("system", instructions), ("human", json.dumps(evidence, default=str))])
            decision = extract_json_object(response.content)
            if not branch:
                approved = validate_decision(profile, state, decision)
                proposed = decision.get("action")
                return {**approved, "recommended_action": proposed if isinstance(proposed, str) else None,
                        "actual_action": approved["action"]}
            key = decision.get("diagnostic")
            reason = decision.get("reason")
            if isinstance(reason, str) and reason.strip():
                if decision.get("action") == "stop":
                    return stop(f"Branch closed: {branch['gate']}. {reason}")
                if decision.get("action") == "diagnose" and key in options:
                    return dict(action="diagnose", diagnostic=key, direction=options[key],
                                reason=reason, closed_branch=branch, changes={})
            instructions += " Invalid choice. Use only a listed diagnostic key or stop."
        return stop("Invalid closed-branch decision")
    except Exception as exc:
        log.warning("Director decision failed: %s", exc)
        return stop(f"Director unavailable or invalid output ({type(exc).__name__})")


def validate_decision(profile, state, decision):
    action = decision.get("action")
    reason = decision.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        return stop("Missing rationale")
    if action == "stop":
        return stop(reason)
    direction = decision.get("direction")
    if not isinstance(action, str) or action not in ENTRY or not isinstance(direction, str) or not direction.strip():
        return stop("Invalid action or direction")
    trial = state.get("trial_context") or {}
    if trial.get("failure") and action not in ("code", "validate"):
        return stop("Resolve the failed trial before changing the experiment")
    if action == "research" and profile.get("director", {}).get("skip_research"):
        return stop("Research disabled for this continuation")
    if action == "redesign" and not state.get("refined_ideas"):
        return stop("No reviewed idea to redesign")
    if action in ("research", "ideate", "redesign"):
        previous = [state.get("research_direction", ""), state.get("root_research_direction", "")]
        previous.extend(item.get("direction") or "" for item in state.get("director_history", []))
        if direction.strip().casefold() in {text.strip().casefold() for text in previous}:
            return stop("Repeated direction")
    if action in ("code", "tune", "validate"):
        impl = trial.get("implementation")
        if not impl or not impl.get("script_path"):
            return stop("Missing parent implementation")
        source = Path(impl["script_path"])
        if not source.is_file() or hashlib.sha256(FileStore.binary(source)).hexdigest() != trial.get("sha256"):
            return stop("Parent implementation missing or changed")
    changes = decision.get("changes", {})
    if not isinstance(changes, dict) or (action != "tune" and changes):
        return stop("Unexpected parameter changes")
    if action == "tune":
        if len(changes) != 1:
            return stop("Change exactly one parameter")
        key, value = next(iter(changes.items()))
        bounds = profile["director"].get("parameters", {}).get(key)
        if not bounds or type(value) not in (int, float) or not math.isfinite(value):
            return stop("Unsupported parameter or value")
        if not bounds[0] <= value <= bounds[1] or value == trial["parameters"].get(key):
            return stop("Out-of-range or unchanged parameter")
    for prior in state.get("director_history", []):
        if action in ("tune", "validate") and prior.get("sha256") == trial.get("sha256"):
            target = {**trial["parameters"], **changes}
            if action == "tune" and prior.get("parameters") == target:
                return stop("Already tested these parameters")
            if action == "validate" and prior.get("action") == "validate" and prior.get("parameters") == target:
                return stop("Repeated validation")
        if prior.get("action") != action:
            continue
        if action not in ("tune", "validate") and (prior.get("direction") or "").casefold() == direction.strip().casefold():
            return stop("Repeated direction")
    return dict(action=action, direction=direction.strip(), reason=reason, changes=changes)


def followup(state, decision):
    """Build a clean seed. Never inherit scores, execution artifacts or errors."""
    action = decision["action"]
    trial = state.get("trial_context") or {}
    record = {
        **decision, "sha256": trial.get("sha256"), "parent_id": trial.get("id"),
        "trial_index": trial.get("index"), "trial_name": trial.get("name"),
        "input_digest": trial.get("input_digest"), "parameters": trial.get("parameters", {}),
        "metrics": [r.get("metrics") or {} for r in state.get("experiment_results", [])],
    }
    seed = {"director_history": [*state.get("director_history", []), record]}
    if action == "diagnose":
        seed.update(closed_branch=decision["closed_branch"], diagnostic=decision["diagnostic"])
        return "execute_experiment", seed
    if action != "research":
        seed.update({key: state[key] for key in RESEARCH if key in state})
    if action in ("advance", "redesign", "code", "tune", "validate"):
        seed["refined_ideas"] = state.get("refined_ideas", [])
    if action == "advance":
        seed.update(proposals=state["proposals"], implementations=[trial["implementation"]],
                    trial_index=trial["index"] + 1)
        return "prepare_experiment", seed
    if action in ("code", "tune", "validate"):
        impl = trial["implementation"]
        seed["proposals"] = state.get("proposals", [])
        seed["trial_index"] = trial.get("index", 0)
        seed["trial_parameters"] = {**trial["parameters"], **decision["changes"]}
        if action == "code":
            plan = dict(impl.get("plan") or {})
            plan["parameters"] = (trial["trials"][trial["index"]].get("parameters", {})
                                  if trial.get("trials") else seed["trial_parameters"])
            plan.update(proposal_name=impl["proposal_name"], class_name="Revision" + uuid4().hex,
                        requested_change=decision["direction"], failure=trial.get("failure"),
                        previous_source=FileStore.text(Path(impl["script_path"]), encoding="utf-8"))
            seed["implementation_plans"] = [plan]
        else:
            seed["implementations"] = [impl]
    return ENTRY[action], seed
