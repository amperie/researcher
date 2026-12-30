from __future__ import annotations

from typing import Any
from copy import deepcopy
from hashlib import sha256
import json


def fingerprint(value: Any) -> str:
    return sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def candidate_handoffs(state, cfg, names):
    base = build_execution_handoff(state, cfg)
    proposals = base["proposals"]
    if any(not isinstance(p, dict) or not isinstance(p.get("name"), str) or not p["name"].strip()
           for p in proposals):
        raise ValueError("Each proposal needs a name")
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        raise ValueError("Pass selected proposal names as a list")
    available = {p["name"]: p for p in proposals}
    if len(available) != len(proposals):
        raise ValueError("Proposal names must be unique")
    if not names and len(available) == 1:
        names = list(available)
    if not names or len(set(names)) != len(names) or any(n not in available for n in names):
        raise ValueError("Select experiments by exact proposal name")
    result = []
    for name in names:
        plans = [p for p in base["implementation_plans"] if p.get("proposal_name") == name]
        item = deepcopy(dict(base, proposals=[available[name]], implementation_plans=plans, refined_ideas=[]))
        item["candidate_id"] = fingerprint([state["profile_name"], state["session_id"], name])[:24]
        item["revision"] = fingerprint(item)
        result.append(item)
    return result


def build_execution_handoff(state: dict[str, Any], brainstorm_cfg: dict[str, Any]) -> dict[str, Any]:
    plan = dict(state.get("plan_draft") or {})
    return {
        "profile_name": str(state.get("profile_name") or ""),
        "research_direction": str(plan.get("research_direction") or state.get("current_goal") or ""),
        "refined_ideas": list(plan.get("refined_ideas") or []),
        "proposals": list(plan.get("proposals") or []),
        "implementation_plans": list(plan.get("implementation_plans") or []),
        "proposal_seed_planning_notes": "\n".join(str(item) for item in (plan.get("constraints") or [])),
        "success_criteria": list(plan.get("success_criteria") or []),
        "evidence": list((state.get("consensus") or {}).get("evidence") or []),
        "constraints": list(plan.get("constraints") or []),
        "exclusions": list(plan.get("exclusions") or []),
        "source_brainstorm_session_id": str(state.get("session_id") or ""),
        "source_experiment_record_id": str(state.get("source_experiment_record_id") or ""),
        "source_next_step_record_id": str(state.get("source_next_step_record_id") or ""),
        "source_next_step_title": str(state.get("source_next_step_title") or ""),
        "source_proposal_seed_record_id": str(state.get("source_proposal_seed_record_id") or ""),
        "source_proposal_seed_title": str(state.get("source_proposal_seed_title") or ""),
        "root_run_family_id": str(state.get("root_run_family_id") or ""),
        "root_research_direction": str(state.get("root_research_direction") or ""),
        "campaign_id": str(state.get("campaign_id") or ""),
        "campaign_title": str(state.get("campaign_title") or ""),
        "campaign_variant_id": str(state.get("campaign_variant_id") or ""),
        "campaign_variant_title": str(state.get("campaign_variant_title") or ""),
        "campaign_variant_index": int(state.get("campaign_variant_index") or 0),
        "campaign_size": int(state.get("campaign_size") or 0),
        "brainstorm_config_name": str(brainstorm_cfg.get("name") or ""),
    }


def choose_start_node(handoff: dict[str, Any], brainstorm_cfg: dict[str, Any], profile=None) -> str:
    entry = (profile or {}).get("brainstorm_execution", {}).get("start_node")
    if entry:
        return entry
    if (
        _has_concrete_implementation_plan(handoff.get("implementation_plans") or [])
        and (brainstorm_cfg.get("execution_handoff") or {}).get("allow_direct_to_implement", True)
    ):
        from core.graph.nodes.plan_implementation import validate_implementation_plans
        plans = handoff["implementation_plans"]
        if [p["proposal_name"] for p in plans] == [p["name"] for p in handoff["proposals"]]:
            try:
                validate_implementation_plans(plans, (profile or {}).get("planning", {}))
            except (ValueError, TypeError, AttributeError):
                return "plan_implementation"
            return "implement"
    if handoff.get("proposals"):
        return "plan_implementation"
    return str(((brainstorm_cfg.get("execution_handoff") or {}).get("default_start_node") or "propose_experiments"))


def _has_concrete_implementation_plan(plans: list[dict[str, Any]]) -> bool:
    return bool(plans) and all(
        isinstance(item, dict)
        and str(item.get("class_name") or "").strip().lower() not in {"", "unknownclass", "generatedplan"}
        and any(value for key, value in item.items() if key not in {"proposal_name", "class_name"})
        and item.get("proposal_name")
        for item in plans
    )
