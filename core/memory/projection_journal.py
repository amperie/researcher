"""Durable, single-document projection intents for canonical Mongo memory.

No cross-backend transaction is assumed. Owners are intentionally not leased:
an interrupted effect may still be running, so only explicit, quiescent repair
may reclaim an interrupted record.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from core.memory.models import MemoryRecord

_INTENT = "_researcher_projection"
_REVISION = "_researcher_record_revision"
_VERSION = 1


class ProjectionConflict(RuntimeError):
    """The canonical record changed or its projection has an unresolved owner."""


class ProjectionPending(RuntimeError):
    """An identical delivery has unfinished projections requiring explicit repair."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def public_record(doc: dict[str, Any]) -> MemoryRecord:
    return {key: value for key, value in doc.items()
            if key not in {"_id", _INTENT, _REVISION}}


def tombstoned(doc: dict[str, Any]) -> bool:
    return (doc.get(_INTENT) or {}).get("operation") == "delete"


def claim(intent: dict[str, Any], *, recover_interrupted: bool = False) -> dict[str, Any]:
    """Claim an intent; recovery is explicit, never based on elapsed time."""
    claimed = deepcopy(intent)
    if (claimed.get("owner") or any(t.get("effect_unknown") for t in claimed["targets"].values())) and not recover_interrupted:
        raise ProjectionConflict("Projection workflow is owned; stop the original writer before explicit recovery")
    for target in claimed["targets"].values():
        if target["status"] == "running":
            if not recover_interrupted:
                raise ProjectionConflict("Interrupted projection requires explicit quiescent recovery")
            target["status"] = "pending"
        target.pop("effect_unknown", None)
    claimed["owner"] = uuid4().hex
    return claimed


class MongoProjectionJournal:
    """Internal compare-and-set journal, stored alongside the old record shape."""

    def __init__(self, collection: Any, *, domain: str | None,
                 content_hash: Callable[[Any], str], duplicate_key_error: type[Exception]) -> None:
        self.collection = collection
        self.domain = domain
        self.content_hash = content_hash
        self.duplicate_key_error = duplicate_key_error

    def new_intent(self, record: MemoryRecord, plan: dict[str, Any], *,
                   graph_enabled: bool, operation: str = "upsert", bindings: dict[str, Any] | None = None) -> dict[str, Any]:
        return {
            "version": _VERSION,
            "generation": uuid4().hex,
            "source_hash": self.content_hash(record),
            "plan_hash": self.content_hash({"plan": plan, "graph_enabled": graph_enabled}),
            "operation": operation,
            "graph_enabled": graph_enabled,
            "bindings": bindings or {},
            "plan": deepcopy(plan),
            "owner": None,
            "created_at": now(),
            "targets": {
                "vector": {"status": "pending", "attempts": 0},
                "graph": {"status": "pending" if graph_enabled else "deferred", "attempts": 0},
            },
        }


    def read_intent(self, doc: dict[str, Any]) -> dict[str, Any] | None:
        intent = doc.get(_INTENT)
        if intent is None:
            return None
        if not isinstance(intent, dict) or intent.get("version") != _VERSION:
            raise ProjectionConflict("Unknown memory projection intent version; manual migration is required")
        if intent.get("source_hash") != self.content_hash(public_record(doc)):
            raise ProjectionConflict("Memory source changed outside its projection journal; manual inspection is required")
        if intent.get("plan_hash") != self.content_hash({"plan": intent.get("plan"), "graph_enabled": intent.get("graph_enabled")}):
            raise ProjectionConflict("Stored projection plan changed; manual inspection is required")
        if "materialized_graph" in intent and intent.get("graph_hash") != self.content_hash(intent["materialized_graph"]):
            raise ProjectionConflict("Stored graph payload changed; manual inspection is required")
        return deepcopy(intent)

    def summary(self, doc: dict[str, Any]) -> dict[str, Any]:
        """Expose diagnostic status without embedding stored projection payloads."""
        result: dict[str, Any] = {"record_id": doc.get("record_id"), "domain": doc.get("domain")}
        intent = self.read_intent(doc)
        if intent is None:
            return {**result, "status": "legacy", "source_hash": self.content_hash(public_record(doc))}
        return {
            **result,
            **{key: intent[key] for key in ("version", "generation", "source_hash", "operation", "targets")},
            "interrupted": bool(intent.get("owner")),
            "requires_quiescence": bool(intent.get("owner")) or any(t.get("effect_unknown") for t in intent["targets"].values()),
            "target_bindings": intent.get("bindings", {}),
        }

    def _scope(self, filters: dict[str, Any]) -> dict[str, Any]:
        if self.domain:
            return {"$and": [filters, {"domain": self.domain}]}
        return filters

    def snapshot(self, record_id: str) -> dict[str, Any] | None:
        matches = list(self.collection.find(self._scope({"record_id": record_id})).limit(2))
        if len(matches) > 1:
            raise ProjectionConflict("Duplicate historical record IDs; resolve ambiguity before proceeding")
        return matches[0] if matches else None

    def snapshots(self, filters: dict[str, Any], *, limit: int,
                  include_deleted: bool = True, ordered: bool = False) -> Iterator[dict[str, Any]]:
        scoped = self._scope(filters)
        if not include_deleted:
            scoped = {"$and": [scoped, {f"{_INTENT}.operation": {"$ne": "delete"}}]}
        cursor = self.collection.find(scoped)
        if ordered:
            cursor = cursor.sort("record_id", 1)
        return iter(cursor.limit(limit))

    def replace(self, observed: dict[str, Any] | None, record: MemoryRecord,
                intent: dict[str, Any] | None) -> dict[str, Any]:
        """Atomically replace the canonical source and intent, fenced by revision."""
        if self.domain and record.get("domain") != self.domain:
            raise ValueError("Memory domain does not match the configured profile")
        doc = dict(public_record(record))
        if not doc.get("record_id"):
            raise ValueError("Memory record_id is required")
        doc[_REVISION] = uuid4().hex
        if intent is not None:
            doc[_INTENT] = deepcopy(intent)
        if observed is None:
            # Existing legacy Mongo _ids are untouched. Deterministic _id only
            # fences concurrent first writes through the new writer.
            doc["_id"] = "researcher-memory-v1:" + self.content_hash(
                [doc.get("domain") if self.domain else None, doc["record_id"]])
            try:
                self.collection.insert_one(doc)
            except self.duplicate_key_error as exc:
                raise ProjectionConflict("Concurrent first write; retry after inspecting current record") from exc
        else:
            # Legacy duplicate identities must never be replayed or replaced
            # nondeterministically (including bulk reconciliation).
            current = self.snapshot(str(record["record_id"]))
            if current is None or current["_id"] != observed["_id"]:
                raise ProjectionConflict("Canonical record identity changed")
            doc["_id"] = observed["_id"]
            revision = observed.get(_REVISION)
            key = {"_id": observed["_id"],
                   _REVISION: revision if revision is not None else {"$exists": False}}
            result = self.collection.replace_one(key, doc)
            if result.matched_count != 1:
                raise ProjectionConflict("Canonical memory changed during projection workflow")
        return doc

    def write_canonical(self, record: MemoryRecord) -> None:
        """Preserve document-only extension API; invalidate obsolete intents."""
        observed = self.snapshot(str(record.get("record_id") or ""))
        old = self.read_intent(observed) if observed is not None else None
        if old and (old.get("owner") or old.get("operation") == "delete"
                    or any(t.get("effect_unknown") for t in old["targets"].values())):
            raise ProjectionConflict("Cannot overwrite an owned or deleted memory record")
        if old and old["source_hash"] == self.content_hash(public_record(record)):
            return
        self.replace(observed, record, None)
