"""Pure canonical-record presentation and vector projection transformations."""
from typing import Any
from core.memory.models import MemoryRecord


def default_memory_record_to_artifact(record: MemoryRecord, *, source_name: str, distance: float | None = None) -> dict[str, Any]:
    """Convert a canonical memory record into a generic research artifact."""
    metadata = dict(record.get("metadata") or {})
    assessment = metadata.get("assessment")
    lessons = metadata.get("lessons") or []
    direction = metadata.get("research_direction")
    title_parts = [record.get("title") or record.get("record_id", "memory")]
    if assessment:
        title_parts.append(f"[{assessment}]")

    summary = str(record.get("summary") or "")
    if direction and "Direction:" not in summary:
        summary = f"Direction: {direction}\n{summary}".strip()
    if lessons:
        lesson_lines = "\n".join(f"- {lesson}" for lesson in lessons[:3])
        summary = f"{summary}\nKey lessons:\n{lesson_lines}".strip()

    return {
        "artifact_id": f"memory:{record.get('record_id', 'unknown')}",
        "source": source_name,
        "source_type": record.get("kind", "memory"),
        "title": " ".join(title_parts),
        "summary": summary,
        "metadata": {
            **metadata,
            "domain": record.get("domain", ""),
            "kind": record.get("kind", ""),
            "object_type": record.get("object_type", ""),
            "object_key": record.get("object_key", ""),
            "object_role": record.get("object_role", ""),
            "distance": distance,
        },
        "raw": record,
    }


def default_memory_projection(record: MemoryRecord) -> dict[str, Any]:
    """Build default vector and graph projections for a canonical memory record."""
    metadata = dict(record.get("metadata") or {})
    domain = str(record.get("domain") or metadata.get("profile") or "")
    return {
        "embedding_text": _embedding_text(record),
        "vector_metadata": {
            "record_id": record.get("record_id", ""),
            "domain": domain,
            "memory_kind": record.get("kind", ""),
            "object_type": record.get("object_type", ""),
            "object_key": record.get("object_key", ""),
            "object_role": record.get("object_role", ""),
            "schema_version": record.get("schema_version", "1"),
            "title": record.get("title", ""),
            "tags": "|".join(str(tag) for tag in (record.get("tags") or [])[:20]),
            **_scalar_metadata(metadata),
            "memory_summary": record.get("summary", ""),
        },
        "kg_update": {"record_id": str(record.get("record_id") or ""), "domain": domain, "nodes": [], "relations": []},
    }


def record_from_vector_hit(hit: dict[str, Any]) -> MemoryRecord:
    """Fallback record synthesis when the document store cannot hydrate a full record."""
    metadata = dict(hit.get("metadata") or {})
    return {
        "record_id": str(hit.get("id") or metadata.get("record_id") or "unknown"),
        "domain": str(metadata.get("domain") or metadata.get("profile") or ""),
        "kind": str(metadata.get("memory_kind") or "memory"),
        "object_type": str(metadata.get("object_type") or ""),
        "object_key": str(metadata.get("object_key") or ""),
        "object_role": str(metadata.get("object_role") or ""),
        "schema_version": str(metadata.get("schema_version") or "1"),
        "title": str(metadata.get("title") or metadata.get("proposal_name") or hit.get("id") or "memory"),
        "summary": str(metadata.get("memory_summary") or hit.get("document") or ""),
        "content": {},
        "metadata": metadata,
        "tags": list(metadata.get("tags") or []),
        "created_at": str(metadata.get("created_at") or metadata.get("inserted_at") or ""),
    }


def _embedding_text(record: MemoryRecord) -> str:
    title = str(record.get("title") or "")
    summary = str(record.get("summary") or "")
    content = record.get("content") or {}
    extra_parts: list[str] = []
    direction = (record.get("metadata") or {}).get("research_direction")
    if direction:
        extra_parts.append(f"Direction: {direction}")
    proposal = content.get("proposal") if isinstance(content, dict) else None
    if isinstance(proposal, dict):
        if proposal.get("description"):
            extra_parts.append(f"Description: {proposal['description']}")
        if proposal.get("dataset"):
            extra_parts.append(f"Dataset: {proposal['dataset']}")
        if proposal.get("detector"):
            extra_parts.append(f"Detector: {proposal['detector']}")
    return "\n".join(part for part in [title, summary, *extra_parts] if part).strip()


def _scalar_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    compact: dict[str, Any] = {}
    for key, value in metadata.items():
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            compact[key] = value
        elif isinstance(value, bool):
            compact[key] = value
        elif isinstance(value, list) and all(isinstance(item, str) for item in value[:20]):
            compact[key] = " | ".join(str(item) for item in value[:20])
    return compact


