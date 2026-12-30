"""Canonical prior-experiment evidence independent of storage drivers."""
from datetime import datetime, timezone
from typing import Any
from core.memory.models import MemoryRecord
from core.memory.relations import _experiment_entities, _experiment_relations
from core.result_identity import result_scope, scoped_result_key


def build_experiment_memory_records(profile: dict[str, Any], state: dict[str, Any]) -> list[MemoryRecord]:
    """Build canonical memory records from generic experiment results."""
    records: list[MemoryRecord] = []
    experiment_results = state.get("experiment_results") or []
    models = state.get("models") or []
    evaluation_summary = state.get("evaluation_summary") or {}
    direction = state.get("research_direction", "")
    root_run_family_id = str(state.get("root_run_family_id") or "")
    root_research_direction = str(state.get("root_research_direction") or direction or "")
    source_next_step_record_id = str(state.get("source_next_step_record_id") or "")
    source_next_step_title = str(state.get("source_next_step_title") or "")
    source_proposal_seed_record_id = str(state.get("source_proposal_seed_record_id") or "")
    source_proposal_seed_title = str(state.get("source_proposal_seed_title") or "")
    campaign_id = str(state.get("campaign_id") or "")
    campaign_title = str(state.get("campaign_title") or "")
    campaign_variant_id = str(state.get("campaign_variant_id") or "")
    campaign_variant_title = str(state.get("campaign_variant_title") or "")
    campaign_variant_index = int(state.get("campaign_variant_index") or 0)
    campaign_size = int(state.get("campaign_size") or 0)
    model_by_exp = {m.get("experiment_id"): m for m in models}

    for result in experiment_results:
        experiment_id = str(result.get("experiment_id") or "")
        proposal_name = str(result.get("proposal_name") or "unknown")
        scope = result_scope({**state, "profile_name": profile.get("name")}, result)
        record_key = (scoped_result_key(str(profile.get("name") or ""),
                                        scope["checkpoint_origin_run_id"], experiment_id or proposal_name)
                      if scope else experiment_id or proposal_name)
        proposal = result.get("proposal") or {}
        metrics = result.get("metrics") or {}
        model = model_by_exp.get(experiment_id) or result.get("model") or {}
        inserted_at = (str(result.get("canonical_inserted_at") or "")
                       if scope and result.get("canonical_record_id") == record_key
                       and result.get("canonical_persistence") == "completed" else "") or datetime.now(timezone.utc).isoformat()
        assessment = _proposal_assessment(proposal_name, evaluation_summary)
        lessons = _proposal_lessons(proposal_name, evaluation_summary)
        hypothesis_supported = _proposal_hypothesis_supported(proposal_name, evaluation_summary)
        summary = _build_memory_summary(
            profile=profile,
            direction=direction,
            proposal_name=proposal_name,
            proposal=proposal,
            metrics=metrics,
            assessment=assessment,
            lessons=lessons,
            hypothesis_supported=hypothesis_supported,
        )

        record: MemoryRecord = {
            "record_id": record_key,
            "domain": str(profile.get("name") or ""),
            "kind": "prior_experiment",
            "object_type": "experiment_result",
            "object_key": record_key,
            "object_role": "result",
            "schema_version": "1",
            "title": proposal_name,
            "summary": summary,
            "content": {
                **scope,
                "experiment_id": experiment_id,
                "proposal_name": proposal_name,
                "proposal": proposal,
                "metrics": metrics,
                "model": model,
                "evaluation_summary": evaluation_summary,
                **{key: state[key] for key in ("source_brainstorm_session_id", "brainstorm_candidate_id",
                    "brainstorm_revision", "brainstorm_run_id", "brainstorm_evidence", "brainstorm_success_criteria") if key in state},
                "research_direction": direction,
                "root_run_family_id": root_run_family_id,
                "root_research_direction": root_research_direction,
                "campaign_id": campaign_id,
                "campaign_title": campaign_title,
                "campaign_variant_id": campaign_variant_id,
                "campaign_variant_title": campaign_variant_title,
                "campaign_variant_index": campaign_variant_index,
                "campaign_size": campaign_size,
                "artifacts": result.get("artifacts") or {},
            },
            "metadata": {
                **scope,
                "experiment_id": experiment_id,
                "proposal_name": proposal_name,
                "profile": profile.get("name", ""),
                "research_direction": direction,
                "proposal_description": proposal.get("description", ""),
                "dataset": proposal.get("dataset", ""),
                "detector": proposal.get("detector", ""),
                "assessment": assessment,
                "hypothesis_supported": hypothesis_supported,
                "lessons": lessons,
                "root_run_family_id": root_run_family_id,
                "root_research_direction": root_research_direction,
                "inserted_at": inserted_at,
                "mlflow_run_id": result.get("mlflow_run_id") or model.get("mlflow_run_id") or "",
                "source_next_step_record_id": source_next_step_record_id,
                "source_next_step_title": source_next_step_title,
                "source_proposal_seed_record_id": source_proposal_seed_record_id,
                "source_proposal_seed_title": source_proposal_seed_title,
                "campaign_id": campaign_id,
                "campaign_title": campaign_title,
                "campaign_variant_id": campaign_variant_id,
                "campaign_variant_title": campaign_variant_title,
                "campaign_variant_index": campaign_variant_index,
                "campaign_size": campaign_size,
                **{k: float(v) for k, v in metrics.items() if isinstance(v, (int, float)) and not isinstance(v, bool) and k not in scope and k not in {"experiment_id", "profile", "proposal_name", "root_run_family_id", "root_research_direction", "campaign_id", "campaign_variant_id"}},
            },
            "tags": [str(profile.get("name") or ""), "prior_experiment"],
            "created_at": inserted_at,
            **({"lineage": {"run_id": scope["checkpoint_run_id"], "node": "store_results"}} if scope else {}),
            "source_run_id": str(result.get("mlflow_run_id") or model.get("mlflow_run_id") or "") or None,
            "entities": _experiment_entities(profile, proposal_name, proposal, record_key),
            "relations": _experiment_relations(
                profile,
                proposal_name,
                proposal,
                record_key,
                source_next_step_record_id=source_next_step_record_id,
                source_next_step_title=source_next_step_title,
                campaign_id=campaign_id,
                campaign_title=campaign_title,
                campaign_variant_id=campaign_variant_id,
                campaign_variant_title=campaign_variant_title,
            ),
        }
        records.append(record)
    return records


def _build_memory_summary(
    *,
    profile: dict[str, Any],
    direction: str,
    proposal_name: str,
    proposal: dict[str, Any],
    metrics: dict[str, Any],
    assessment: str,
    lessons: list[str],
    hypothesis_supported: bool | None,
) -> str:
    lines = [
        f"Profile: {profile.get('name', '')}",
        f"Direction: {direction}",
        f"Proposal: {proposal_name}",
        f"Description: {proposal.get('description', '')}",
        f"Dataset: {proposal.get('dataset', '')}",
        f"Detector: {proposal.get('detector', '')}",
        f"Metrics: {metrics}",
    ]
    if assessment:
        lines.append(f"Assessment: {assessment}")
    if hypothesis_supported is not None:
        lines.append(f"Hypothesis supported: {hypothesis_supported}")
    if lessons:
        lines.append("Lessons:")
        lines.extend(f"- {lesson}" for lesson in lessons[:5])
    return "\n".join(lines)


def _proposal_analysis(proposal_name: str, evaluation_summary: dict[str, Any]) -> dict[str, Any]:
    llm_analysis = evaluation_summary.get("llm_analysis") or {}
    per_proposal = llm_analysis.get("per_proposal") or []
    for item in per_proposal:
        if item.get("proposal_name") == proposal_name:
            return item
    return {}


def _proposal_assessment(proposal_name: str, evaluation_summary: dict[str, Any]) -> str:
    return str(_proposal_analysis(proposal_name, evaluation_summary).get("assessment") or "")


def _proposal_hypothesis_supported(proposal_name: str, evaluation_summary: dict[str, Any]) -> bool | None:
    analysis = _proposal_analysis(proposal_name, evaluation_summary)
    if "hypothesis_supported" in analysis:
        return bool(analysis.get("hypothesis_supported"))
    return None


def _proposal_lessons(proposal_name: str, evaluation_summary: dict[str, Any]) -> list[str]:
    analysis = _proposal_analysis(proposal_name, evaluation_summary)
    lessons: list[str] = []
    interpretation = analysis.get("interpretation")
    if interpretation:
        lessons.append(str(interpretation))
    for feature in analysis.get("key_features") or []:
        lessons.append(f"Important feature: {feature}")
    return lessons
