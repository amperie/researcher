"""Storage-independent semantic assertions emitted by canonical record builders."""
from typing import Any
from core.memory.models import MemoryEntity, MemoryRelation


def _experiment_entities(
    profile: dict[str, Any],
    proposal_name: str,
    proposal: dict[str, Any],
    experiment_key: str,
) -> list[MemoryEntity]:
    domain = str(profile.get("name") or "")
    entities: list[MemoryEntity] = [
        {
            "entity_type": "proposal",
            "key": proposal_name,
            "name": proposal_name,
            "metadata": {"domain": domain},
        }
    ]
    if experiment_key:
        entities.append({
            "entity_type": "experiment_result",
            "key": experiment_key,
            "name": experiment_key,
            "metadata": {"domain": domain},
        })
    dataset = proposal.get("dataset")
    if dataset:
        entities.append({
            "entity_type": "dataset",
            "key": str(dataset),
            "name": str(dataset),
            "metadata": {"domain": domain},
        })
    detector = proposal.get("detector")
    if detector:
        entities.append({
            "entity_type": "detector",
            "key": str(detector),
            "name": str(detector),
            "metadata": {"domain": domain},
        })
    return entities


def _experiment_relations(
    profile: dict[str, Any],
    proposal_name: str,
    proposal: dict[str, Any],
    experiment_key: str,
    *,
    source_next_step_record_id: str = "",
    source_next_step_title: str = "",
    campaign_id: str = "",
    campaign_title: str = "",
    campaign_variant_id: str = "",
    campaign_variant_title: str = "",
) -> list[MemoryRelation]:
    relations: list[MemoryRelation] = []
    if campaign_id:
        relations.append({
            "relation_type": "campaign_runs",
            "source_type": "campaign",
            "source_key": campaign_title or campaign_id,
            "target_type": "experiment_result",
            "target_key": experiment_key,
            "metadata": {
                "domain": profile.get("name", ""),
                "campaign_id": campaign_id,
                "campaign_variant_id": campaign_variant_id,
                "campaign_variant_title": campaign_variant_title,
            },
        })
    if experiment_key:
        relations.append({
            "relation_type": "executed_as",
            "source_type": "proposal",
            "source_key": proposal_name,
            "target_type": "experiment_result",
            "target_key": experiment_key,
            "metadata": {"domain": profile.get("name", "")},
        })
    if source_next_step_title:
        relations.append({
            "relation_type": "inspires_proposal",
            "source_type": "next_step",
            "source_key": source_next_step_title,
            "target_type": "proposal",
            "target_key": proposal_name,
            "metadata": {
                "domain": profile.get("name", ""),
                "source_next_step_record_id": source_next_step_record_id,
            },
        })
    dataset = proposal.get("dataset")
    if dataset:
        relations.append({
            "relation_type": "tested_on",
            "source_type": "proposal",
            "source_key": proposal_name,
            "target_type": "dataset",
            "target_key": str(dataset),
            "metadata": {"domain": profile.get("name", "")},
        })
    detector = proposal.get("detector")
    if detector:
        relations.append({
            "relation_type": "used_detector",
            "source_type": "proposal",
            "source_key": proposal_name,
            "target_type": "detector",
            "target_key": str(detector),
            "metadata": {"domain": profile.get("name", "")},
        })
    return relations


def _research_summary_entities(
    domain: str,
    direction: str,
    artifacts: list[dict[str, Any]],
    papers: list[dict[str, Any]],
    digests: list[dict[str, Any]],
) -> list[MemoryEntity]:
    entities: list[MemoryEntity] = []
    if direction:
        entities.append({
            "entity_type": "research_direction",
            "key": direction,
            "name": direction,
            "metadata": {"domain": domain},
        })
    for paper in papers[:10]:
        title = str(paper.get("title") or "")
        if title:
            entities.append({
                "entity_type": "paper",
                "key": str(paper.get("arxiv_id") or title),
                "name": title,
                "metadata": {"domain": domain},
            })
    for digest in digests[:10]:
        title = str(digest.get("title") or "")
        if title:
            entities.append({
                "entity_type": "paper_digest",
                "key": str(digest.get("arxiv_id") or title),
                "name": title,
                "metadata": {"domain": domain},
            })
    for artifact in artifacts[:10]:
        artifact_id = str(artifact.get("artifact_id") or "")
        title = str(artifact.get("title") or artifact_id)
        if artifact_id:
            entities.append({
                "entity_type": "research_artifact",
                "key": artifact_id,
                "name": title,
                "metadata": {"domain": domain},
            })
    return entities


def _research_summary_relations(
    domain: str,
    direction: str,
    artifacts: list[dict[str, Any]],
    papers: list[dict[str, Any]],
    digests: list[dict[str, Any]],
) -> list[MemoryRelation]:
    relations: list[MemoryRelation] = []
    if not direction:
        return relations
    for paper in papers[:10]:
        paper_key = str(paper.get("arxiv_id") or paper.get("title") or "")
        if paper_key:
            relations.append({
                "relation_type": "summarizes_paper",
                "source_type": "research_direction",
                "source_key": direction,
                "target_type": "paper",
                "target_key": paper_key,
                "metadata": {"domain": domain},
            })
    for digest in digests[:10]:
        digest_key = str(digest.get("arxiv_id") or digest.get("title") or "")
        if digest_key:
            relations.append({
                "relation_type": "has_digest",
                "source_type": "research_direction",
                "source_key": direction,
                "target_type": "paper_digest",
                "target_key": digest_key,
                "metadata": {"domain": domain},
            })
    for artifact in artifacts[:10]:
        artifact_id = str(artifact.get("artifact_id") or "")
        if artifact_id:
            relations.append({
                "relation_type": "uses_context",
                "source_type": "research_direction",
                "source_key": direction,
                "target_type": "research_artifact",
                "target_key": artifact_id,
                "metadata": {"domain": domain},
            })
    return relations


def _research_artifact_entities(
    domain: str,
    direction: str,
    artifact_id: str,
    artifact: dict[str, Any],
) -> list[MemoryEntity]:
    entities: list[MemoryEntity] = [{
        "entity_type": "research_artifact",
        "key": artifact_id,
        "name": str(artifact.get("title") or artifact_id),
        "metadata": {"domain": domain},
    }]
    if direction:
        entities.append({
            "entity_type": "research_direction",
            "key": direction,
            "name": direction,
            "metadata": {"domain": domain},
        })
    source = str(artifact.get("source") or "")
    if source:
        entities.append({
            "entity_type": "source",
            "key": source,
            "name": source,
            "metadata": {"domain": domain},
        })
    source_type = str(artifact.get("source_type") or "")
    if source_type:
        entities.append({
            "entity_type": "source_type",
            "key": source_type,
            "name": source_type,
            "metadata": {"domain": domain},
        })
    return entities


def _research_artifact_relations(
    domain: str,
    direction: str,
    artifact_id: str,
    artifact: dict[str, Any],
) -> list[MemoryRelation]:
    relations: list[MemoryRelation] = []
    if direction:
        relations.append({
            "relation_type": "informs",
            "source_type": "research_artifact",
            "source_key": artifact_id,
            "target_type": "research_direction",
            "target_key": direction,
            "metadata": {"domain": domain},
        })
    source = str(artifact.get("source") or "")
    if source:
        relations.append({
            "relation_type": "originated_from",
            "source_type": "research_artifact",
            "source_key": artifact_id,
            "target_type": "source",
            "target_key": source,
            "metadata": {"domain": domain},
        })
    source_type = str(artifact.get("source_type") or "")
    if source_type:
        relations.append({
            "relation_type": "categorized_as",
            "source_type": "research_artifact",
            "source_key": artifact_id,
            "target_type": "source_type",
            "target_key": source_type,
            "metadata": {"domain": domain},
        })
    return relations


def _idea_entities(domain: str, direction: str, idea_name: str) -> list[MemoryEntity]:
    entities: list[MemoryEntity] = [{
        "entity_type": "idea",
        "key": idea_name,
        "name": idea_name,
        "metadata": {"domain": domain},
    }]
    if direction:
        entities.append({
            "entity_type": "research_direction",
            "key": direction,
            "name": direction,
            "metadata": {"domain": domain},
        })
    return entities


def _refined_idea_entities(domain: str, direction: str, idea_name: str) -> list[MemoryEntity]:
    entities: list[MemoryEntity] = [{
        "entity_type": "refined_idea",
        "key": idea_name,
        "name": idea_name,
        "metadata": {"domain": domain},
    }]
    if direction:
        entities.append({
            "entity_type": "research_direction",
            "key": direction,
            "name": direction,
            "metadata": {"domain": domain},
        })
    return entities


def _idea_relations(domain: str, direction: str, idea_name: str) -> list[MemoryRelation]:
    if not direction:
        return []
    return [{
        "relation_type": "generated_for",
        "source_type": "idea",
        "source_key": idea_name,
        "target_type": "research_direction",
        "target_key": direction,
        "metadata": {"domain": domain},
    }]


def _refined_idea_relations(domain: str, direction: str, idea_name: str) -> list[MemoryRelation]:
    relations = _idea_relations(domain, direction, idea_name)
    if direction:
        relations.append({
            "relation_type": "refines",
            "source_type": "refined_idea",
            "source_key": idea_name,
            "target_type": "research_direction",
            "target_key": direction,
            "metadata": {"domain": domain},
        })
    return relations


def _proposal_entities(domain: str, direction: str, proposal_name: str, proposal: dict[str, Any]) -> list[MemoryEntity]:
    entities: list[MemoryEntity] = [{
        "entity_type": "proposal",
        "key": proposal_name,
        "name": proposal_name,
        "metadata": {"domain": domain},
    }]
    if direction:
        entities.append({
            "entity_type": "research_direction",
            "key": direction,
            "name": direction,
            "metadata": {"domain": domain},
        })
    dataset = str(proposal.get("dataset") or "")
    if dataset:
        entities.append({
            "entity_type": "dataset",
            "key": dataset,
            "name": dataset,
            "metadata": {"domain": domain},
        })
    detector = str(proposal.get("detector") or "")
    if detector:
        entities.append({
            "entity_type": "detector",
            "key": detector,
            "name": detector,
            "metadata": {"domain": domain},
        })
    return entities


def _proposal_relations(
    domain: str,
    direction: str,
    proposal_name: str,
    proposal: dict[str, Any],
    *,
    source_next_step_record_id: str = "",
    source_next_step_title: str = "",
    source_proposal_seed_record_id: str = "",
    source_proposal_seed_title: str = "",
    campaign_id: str = "",
    campaign_title: str = "",
    campaign_variant_id: str = "",
    campaign_variant_title: str = "",
) -> list[MemoryRelation]:
    relations: list[MemoryRelation] = []
    if campaign_id:
        relations.append({
            "relation_type": "campaign_includes",
            "source_type": "campaign",
            "source_key": campaign_title or campaign_id,
            "target_type": "proposal",
            "target_key": proposal_name,
            "metadata": {
                "domain": domain,
                "campaign_id": campaign_id,
                "campaign_variant_id": campaign_variant_id,
                "campaign_variant_title": campaign_variant_title,
            },
        })
    if source_proposal_seed_title:
        relations.append({
            "relation_type": "seeded_proposal",
            "source_type": "proposal_seed",
            "source_key": source_proposal_seed_title,
            "target_type": "proposal",
            "target_key": proposal_name,
            "metadata": {
                "domain": domain,
                "source_proposal_seed_record_id": source_proposal_seed_record_id,
            },
        })
    if source_next_step_title:
        relations.append({
            "relation_type": "inspires_proposal",
            "source_type": "next_step",
            "source_key": source_next_step_title,
            "target_type": "proposal",
            "target_key": proposal_name,
            "metadata": {
                "domain": domain,
                "source_next_step_record_id": source_next_step_record_id,
            },
        })
    if direction:
        relations.append({
            "relation_type": "proposed_for",
            "source_type": "proposal",
            "source_key": proposal_name,
            "target_type": "research_direction",
            "target_key": direction,
            "metadata": {"domain": domain},
        })
    dataset = str(proposal.get("dataset") or "")
    if dataset:
        relations.append({
            "relation_type": "targets_dataset",
            "source_type": "proposal",
            "source_key": proposal_name,
            "target_type": "dataset",
            "target_key": dataset,
            "metadata": {"domain": domain},
        })
    detector = str(proposal.get("detector") or "")
    if detector:
        relations.append({
            "relation_type": "uses_detector",
            "source_type": "proposal",
            "source_key": proposal_name,
            "target_type": "detector",
            "target_key": detector,
            "metadata": {"domain": domain},
        })
    return relations


def _implementation_plan_entities(domain: str, proposal_name: str, class_name: str, plan: dict[str, Any]) -> list[MemoryEntity]:
    entities: list[MemoryEntity] = [
        {
            "entity_type": "proposal",
            "key": proposal_name,
            "name": proposal_name,
            "metadata": {"domain": domain},
        },
        {
            "entity_type": "implementation_plan",
            "key": class_name,
            "name": class_name,
            "metadata": {"domain": domain},
        },
    ]
    base_class = str(plan.get("base_class") or "")
    if base_class:
        entities.append({
            "entity_type": "base_class",
            "key": base_class,
            "name": base_class,
            "metadata": {"domain": domain},
        })
    return entities


def _implementation_plan_relations(domain: str, proposal_name: str, class_name: str, plan: dict[str, Any]) -> list[MemoryRelation]:
    relations: list[MemoryRelation] = [{
        "relation_type": "plans_implementation",
        "source_type": "proposal",
        "source_key": proposal_name,
        "target_type": "implementation_plan",
        "target_key": class_name,
        "metadata": {"domain": domain},
    }]
    base_class = str(plan.get("base_class") or "")
    if base_class:
        relations.append({
            "relation_type": "extends_base_class",
            "source_type": "implementation_plan",
            "source_key": class_name,
            "target_type": "base_class",
            "target_key": base_class,
            "metadata": {"domain": domain},
        })
    return relations


def _validation_entities(domain: str, proposal_name: str, class_name: str) -> list[MemoryEntity]:
    return [
        {
            "entity_type": "proposal",
            "key": proposal_name,
            "name": proposal_name,
            "metadata": {"domain": domain},
        },
        {
            "entity_type": "implementation",
            "key": class_name,
            "name": class_name,
            "metadata": {"domain": domain},
        },
        {
            "entity_type": "validation",
            "key": class_name,
            "name": class_name,
            "metadata": {"domain": domain},
        },
    ]


def _validation_relations(domain: str, proposal_name: str, class_name: str, validation: dict[str, Any]) -> list[MemoryRelation]:
    return [
        {
            "relation_type": "validates",
            "source_type": "validation",
            "source_key": class_name,
            "target_type": "implementation",
            "target_key": class_name,
            "metadata": {"domain": domain, "passed": validation.get("passed")},
        },
        {
            "relation_type": "belongs_to_proposal",
            "source_type": "validation",
            "source_key": class_name,
            "target_type": "proposal",
            "target_key": proposal_name,
            "metadata": {"domain": domain},
        },
    ]


def _implementation_entities(domain: str, proposal_name: str, class_name: str) -> list[MemoryEntity]:
    return [
        {
            "entity_type": "proposal",
            "key": proposal_name,
            "name": proposal_name,
            "metadata": {"domain": domain},
        },
        {
            "entity_type": "implementation",
            "key": class_name,
            "name": class_name,
            "metadata": {"domain": domain},
        },
    ]


def _implementation_relations(domain: str, proposal_name: str, class_name: str) -> list[MemoryRelation]:
    return [{
        "relation_type": "implements",
        "source_type": "implementation",
        "source_key": class_name,
        "target_type": "proposal",
        "target_key": proposal_name,
        "metadata": {"domain": domain},
    }]


def _artifact_entities(
    domain: str,
    proposal_name: str,
    artifact_id: str,
    artifact_type: str,
    artifact: dict[str, Any],
) -> list[MemoryEntity]:
    entities: list[MemoryEntity] = [
        {
            "entity_type": "proposal",
            "key": proposal_name,
            "name": proposal_name,
            "metadata": {"domain": domain},
        },
        {
            "entity_type": artifact_type,
            "key": artifact_id,
            "name": proposal_name,
            "metadata": {"domain": domain},
        },
    ]
    dataset = str(artifact.get("dataset") or "")
    if dataset:
        entities.append({
            "entity_type": "dataset",
            "key": dataset,
            "name": dataset,
            "metadata": {"domain": domain},
        })
    detector = str(artifact.get("detector") or "")
    if detector:
        entities.append({
            "entity_type": "detector",
            "key": detector,
            "name": detector,
            "metadata": {"domain": domain},
        })
    return entities


def _artifact_relations(
    domain: str,
    proposal_name: str,
    artifact_id: str,
    artifact_type: str,
    artifact: dict[str, Any],
) -> list[MemoryRelation]:
    relations: list[MemoryRelation] = [{
        "relation_type": "produced_artifact",
        "source_type": "proposal",
        "source_key": proposal_name,
        "target_type": artifact_type,
        "target_key": artifact_id,
        "metadata": {"domain": domain, "status": artifact.get("status")},
    }]
    dataset = str(artifact.get("dataset") or "")
    if dataset:
        relations.append({
            "relation_type": "materializes_dataset",
            "source_type": artifact_type,
            "source_key": artifact_id,
            "target_type": "dataset",
            "target_key": dataset,
            "metadata": {"domain": domain},
        })
    detector = str(artifact.get("detector") or "")
    if detector:
        relations.append({
            "relation_type": "for_detector",
            "source_type": artifact_type,
            "source_key": artifact_id,
            "target_type": "detector",
            "target_key": detector,
            "metadata": {"domain": domain},
        })
    return relations


def _evaluation_entities(domain: str, direction: str, evaluation: dict[str, Any]) -> list[MemoryEntity]:
    entities: list[MemoryEntity] = [{
        "entity_type": "evaluation_summary",
        "key": str(evaluation.get("best_proposal") or "evaluation_summary"),
        "name": str(evaluation.get("best_proposal") or "evaluation_summary"),
        "metadata": {"domain": domain},
    }]
    if direction:
        entities.append({
            "entity_type": "research_direction",
            "key": direction,
            "name": direction,
            "metadata": {"domain": domain},
        })
    best_proposal = str(evaluation.get("best_proposal") or "")
    if best_proposal:
        entities.append({
            "entity_type": "proposal",
            "key": best_proposal,
            "name": best_proposal,
            "metadata": {"domain": domain},
        })
    return entities


def _evaluation_relations(domain: str, direction: str, evaluation: dict[str, Any]) -> list[MemoryRelation]:
    relations: list[MemoryRelation] = []
    eval_key = str(evaluation.get("best_proposal") or "evaluation_summary")
    if direction:
        relations.append({
            "relation_type": "evaluates_direction",
            "source_type": "evaluation_summary",
            "source_key": eval_key,
            "target_type": "research_direction",
            "target_key": direction,
            "metadata": {"domain": domain},
        })
    best_proposal = str(evaluation.get("best_proposal") or "")
    if best_proposal:
        relations.append({
            "relation_type": "selects_best_proposal",
            "source_type": "evaluation_summary",
            "source_key": eval_key,
            "target_type": "proposal",
            "target_key": best_proposal,
            "metadata": {"domain": domain, "best_metric_value": evaluation.get("best_metric_value")},
        })
    return relations


def _next_step_entities(domain: str, direction: str, title: str, step: dict[str, Any]) -> list[MemoryEntity]:
    entities: list[MemoryEntity] = [{
        "entity_type": "next_step",
        "key": title,
        "name": title,
        "metadata": {"domain": domain},
    }]
    if direction:
        entities.append({
            "entity_type": "research_direction",
            "key": direction,
            "name": direction,
            "metadata": {"domain": domain},
        })
    suggested = str(step.get("suggested_direction") or "")
    if suggested:
        entities.append({
            "entity_type": "suggested_direction",
            "key": suggested,
            "name": suggested,
            "metadata": {"domain": domain},
        })
    return entities


def _next_step_relations(domain: str, direction: str, title: str, step: dict[str, Any]) -> list[MemoryRelation]:
    relations: list[MemoryRelation] = []
    if direction:
        relations.append({
            "relation_type": "follows_from",
            "source_type": "next_step",
            "source_key": title,
            "target_type": "research_direction",
            "target_key": direction,
            "metadata": {"domain": domain, "priority": step.get("priority")},
        })
    suggested = str(step.get("suggested_direction") or "")
    if suggested:
        relations.append({
            "relation_type": "suggests_direction",
            "source_type": "next_step",
            "source_key": title,
            "target_type": "suggested_direction",
            "target_key": suggested,
            "metadata": {"domain": domain},
        })
    return relations


