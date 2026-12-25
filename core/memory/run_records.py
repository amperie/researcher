"""Storage-independent canonical run anchors."""
from datetime import datetime, timezone
from typing import Any

from researcher.titles import short_title
from core.memory.fingerprints import fingerprint_json
from core.memory.models import MemoryRecord
from core.result_identity import result_scope


def build_pipeline_run_memory_records(profile: dict[str, Any], state: dict[str, Any]) -> list[MemoryRecord]:
    """Build a lightweight run anchor even when no experiment result exists."""
    domain = str(profile.get("name") or state.get("profile_name") or "")
    direction = str(state.get("research_direction") or "")
    family_id = str(state.get("root_run_family_id") or "")
    if not family_id and not direction:
        return []
    root_direction = str(state.get("root_research_direction") or direction)
    scope = result_scope(state)
    run_key = fingerprint_json({
        **scope,
        "domain": domain,
        "family_id": family_id,
        "direction": direction,
        "source_next_step_record_id": state.get("source_next_step_record_id") or "",
        "source_proposal_seed_record_id": state.get("source_proposal_seed_record_id") or "",
        "campaign_variant_id": state.get("campaign_variant_id") or "",
    })
    record_id = f"pipeline_run:{run_key}"
    counts = {
        "n_ideas": len(state.get("ideas") or []),
        "n_refined_ideas": len(state.get("refined_ideas") or []),
        "n_proposals": len(state.get("proposals") or []),
        "n_experiment_results": len(state.get("experiment_results") or []),
        "n_next_steps": len(state.get("next_steps") or []),
    }
    return [{
        "record_id": record_id,
        "domain": domain,
        "kind": "pipeline_run",
        "object_type": "pipeline_run",
        "object_key": run_key,
        "object_role": "run",
        "schema_version": "1",
        "title": short_title(state.get("campaign_variant_title") or direction, domain),
        "summary": (
            f"Direction: {direction}\n"
            f"Ideas: {counts['n_ideas']}\n"
            f"Proposals: {counts['n_proposals']}\n"
            f"Experiment results: {counts['n_experiment_results']}\n"
            f"Next steps: {counts['n_next_steps']}"
        ).strip(),
        "content": {
            **scope,
            "research_direction": direction,
            "root_run_family_id": family_id,
            "root_research_direction": root_direction,
            "source_next_step_record_id": str(state.get("source_next_step_record_id") or ""),
            "source_next_step_title": str(state.get("source_next_step_title") or ""),
            "source_proposal_seed_record_id": str(state.get("source_proposal_seed_record_id") or ""),
            "source_proposal_seed_title": str(state.get("source_proposal_seed_title") or ""),
            "counts": counts,
            "next_step_selection": state.get("next_step_selection") or {},
        },
        "metadata": {
            "profile": domain,
            **scope,
            "research_direction": direction,
            "root_run_family_id": family_id,
            "root_research_direction": root_direction,
            "source_next_step_record_id": str(state.get("source_next_step_record_id") or ""),
            "source_next_step_title": str(state.get("source_next_step_title") or ""),
            "source_proposal_seed_record_id": str(state.get("source_proposal_seed_record_id") or ""),
            "source_proposal_seed_title": str(state.get("source_proposal_seed_title") or ""),
            **counts,
        },
        "tags": [domain, "pipeline_run"],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "entities": [{"entity_type": "research_direction", "key": direction, "name": direction}] if direction else [],
        "relations": [],
    }]
