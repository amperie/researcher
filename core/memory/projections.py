"""Apply and reconcile independently retryable memory projections."""
from __future__ import annotations

from copy import deepcopy
from uuid import uuid4
from researcher.events import span, emit
from typing import Any

from core.memory.defaults import default_memory_projection
from core.memory.models import MemoryRecord, MemoryProjection
from core.memory.projection_journal import (
    MongoProjectionJournal, ProjectionConflict, ProjectionPending,
    claim, now, public_record,
)
from core.memory.research_kg import build_research_kg_update
from core.utils.logger import get_logger

log = get_logger(__name__)

VECTOR_GENERATION = "_researcher_projection_generation"
VECTOR_SOURCE_HASH = "_researcher_source_hash"


class ProjectionCoordinator:
    """Orchestrates effects using a durable record-level ownership fence.

    Backends must upsert/delete idempotently by record_id. Recovery of an
    interrupted owner requires the operator to verify the previous writer has
    stopped. No remote transactional guarantees are implied.
    """

    def __init__(self, journal: MongoProjectionJournal, vector_store: Any,
                 graph_store: Any, profile: dict[str, Any]) -> None:
        self.journal = journal
        self.vector_store = vector_store
        # The configured noop graph backend is disabled, not a destination.
        # Enabling Neo4j later may bind and deliver its deferred intent.
        self.graph_store = None if self._binding(graph_store) == "noop" else graph_store
        self.profile = profile

    @staticmethod
    def _binding(store: Any) -> str | None:
        if store is None:
            return None
        if getattr(type(store), "projection_identity", None) is not None:
            return str(store.projection_identity)
        return f"{type(store).__module__}.{type(store).__qualname__}"

    def _bindings(self, previous: dict[str, Any] | None = None) -> dict[str, Any]:
        bindings = {"vector": self._binding(self.vector_store), "graph": self._binding(self.graph_store)}
        if previous:
            for name, current in bindings.items():
                old = (previous.get("bindings") or {}).get(name)
                if old and current and old != current:
                    raise ProjectionConflict(f"{name} projection destination changed; explicit migration is required")
                if old and not current:
                    bindings[name] = old
        return bindings

    @staticmethod
    def _uncertain(intent: dict[str, Any]) -> bool:
        return bool(intent.get("owner")) or any(t.get("effect_unknown") for t in intent["targets"].values())

    def persist(self, record: MemoryRecord, plan: MemoryProjection) -> None:
        record = public_record(record)
        observed = self.journal.snapshot(str(record.get("record_id") or ""))
        previous = self.journal.read_intent(observed) if observed is not None else None
        if previous and previous["operation"] == "delete":
            raise ProjectionConflict("Deleted memory record cannot be resurrected by delivery")
        if previous and self._uncertain(previous):
            raise ProjectionConflict("Memory projection workflow owned or effect uncertain; verify quiescence and reconcile")
        intent = self.journal.new_intent(record, plan, graph_enabled=self.graph_store is not None,
                                         bindings=self._bindings(previous))
        if previous and all(previous[key] == intent[key] for key in ("source_hash", "plan_hash")):
            if any(target["status"] not in {"completed", "deferred"} for target in previous["targets"].values()):
                raise ProjectionPending("Identical memory delivery has unfinished projections; run reconciliation")
            return
        doc = self.journal.replace(observed, record, claim(intent))
        self._apply(doc)

    def delete(self, record_id: str) -> bool:
        observed = self.journal.snapshot(record_id)
        if observed is None:
            return False
        previous = self.journal.read_intent(observed)
        if previous and previous["operation"] == "delete":
            if previous.get("owner") or any(t["status"] not in {"completed", "deferred"} for t in previous["targets"].values()):
                raise ProjectionPending("Tombstone has unfinished projections; run reconciliation")
            return True
        if previous and self._uncertain(previous):
            raise ProjectionConflict("Cannot delete memory while its projection workflow is owned")
        record = public_record(observed)
        # A missing graph adapter does not establish that no projection exists.
        intent = self.journal.new_intent(record, {}, graph_enabled=True, operation="delete",
                                         bindings=self._bindings(previous))
        doc = self.journal.replace(observed, record, claim(intent))
        self._apply(doc)
        return True

    def reconcile(self, filters: dict[str, Any], *, limit: int, dry_run: bool,
                  include_legacy: bool, rebuild_completed: bool,
                  recover_interrupted: bool, targets: tuple[str, ...] = ("vector", "graph"),
                  ) -> list[dict[str, Any]]:
        results = []
        if not rebuild_completed:
            # Select actionable work before applying the limit; a large prefix
            # of completed records must not starve failed/pending intents.
            field = "_researcher_projection"
            statuses = ["pending", "running", "failed"]
            actionable = [
                {f"{field}.owner": {"$ne": None}},
                {f"{field}.targets.vector.status": {"$in": statuses + (["deferred"] if self.vector_store is not None else [])}},
                {f"{field}.targets.graph.status": {"$in": statuses + (["deferred"] if self.graph_store is not None else [])}},
                {f"{field}.version": {"$exists": True, "$ne": 1}},
            ]
            if include_legacy:
                actionable.append({field: {"$exists": False}})
            filters = {"$and": [filters, {"$or": actionable}]}
        for doc in list(self.journal.snapshots(filters, limit=limit, ordered=True)):
            result: dict[str, Any] = {"record_id": doc["record_id"], "domain": doc.get("domain")}
            try:
                intent = self.journal.read_intent(doc)
                result.update(self.journal.summary(doc))
                if intent is None:
                    if not include_legacy:
                        results.append({**result, "action": "skip_legacy"})
                        continue
                    record = public_record(doc)
                    intent = self.journal.new_intent(record, default_memory_projection(record),
                                        graph_enabled=self.graph_store is not None,
                                                     bindings=self._bindings())
                bindings = self._bindings(intent)
                if self._uncertain(intent) and not recover_interrupted:
                    results.append({**result, "action": "requires_quiescence"})
                    continue
                selected = tuple(
                    name for name in targets
                    if (
                        (intent["targets"][name]["status"] == "running" and recover_interrupted)
                        or intent["targets"][name]["status"] in {"pending", "failed"}
                        or (intent["targets"][name]["status"] == "deferred"
                            and getattr(self, name + "_store") is not None)
                        or (intent["targets"][name]["status"] == "completed" and rebuild_completed)
                    )
                )
                if not selected and not intent.get("owner"):
                    results.append({**result, "action": "up_to_date"})
                    continue
                if dry_run:
                    results.append({**result, "action": "would_reconcile", "selected_targets": list(selected)})
                    continue
                claimed = claim(intent, recover_interrupted=recover_interrupted)
                claimed["bindings"] = bindings
                for name in selected:
                    claimed["targets"][name]["status"] = "pending"
                owned = self.journal.replace(doc, public_record(doc), claimed)
                try:
                    self._apply(owned, targets=selected)
                except Exception as exc:
                    updated = self.journal.snapshot(doc["record_id"])
                    if updated is not None:
                        result.update(self.journal.summary(updated))
                    results.append({**result, "action": "failed", "error": str(exc)})
                    continue
                updated = self.journal.snapshot(doc["record_id"])
                if updated is not None:
                    result.update(self.journal.summary(updated))
                results.append({**result, "action": "reconciled", "selected_targets": list(selected)})
            except Exception as exc:
                results.append({**result, "action": "failed", "error": str(exc)})
        return results

    def reset_graph(self, domain: str, *, limit: int) -> int:
        """Explicit, quiescent whole-domain reset, then replay exact payloads."""
        docs = list(self.journal.snapshots({"domain": domain}, limit=limit + 1, ordered=True))
        if len(docs) > limit:
            raise ProjectionConflict("Graph reset limit would truncate the canonical domain")
        prepared = []
        # Validate all records before making any changes.
        for doc in docs:
            record = public_record(doc)
            previous = self.journal.read_intent(doc)
            intent = previous or self.journal.new_intent(
                record, default_memory_projection(record), graph_enabled=True, bindings=self._bindings())
            if self._uncertain(intent):
                raise ProjectionConflict("Unresolved projection must be repaired before whole-domain graph reset")
            claimed = claim(intent)
            claimed["bindings"] = self._bindings(intent)
            claimed["targets"]["graph"]["status"] = "pending"
            prepared.append((doc, previous, record, claimed))
        owned = []
        try:
            for doc, previous, record, claimed in prepared:
                changed = self.journal.replace(doc, record, claimed)
                owned.append((changed, previous, record))
        except Exception:
            # No graph effect occurred; undo claims where we still own them.
            for changed, previous, record in owned:
                try:
                    self.journal.replace(changed, record, previous)
                except Exception:
                    log.exception("Could not release graph reset preparation claim")
            raise
        # The caller has verified the entire domain is quiescent. All known
        # records are owned and pending before any global operation. A reset
        # failure deliberately leaves owners unresolved for explicit repair.
        self.graph_store.reset(domain=domain)
        failures = []
        for doc, _, _ in owned:
            try:
                self._apply(doc, targets=("graph",))
            except Exception as exc:
                failures.append(exc)
        if failures:
            raise RuntimeError(f"Graph reset succeeded but {len(failures)} record projections failed") from failures[0]
        return len(docs)

    def _apply(self, doc: dict[str, Any], *,
               targets: tuple[str, ...] = ("vector", "graph")) -> None:
        with span("memory.project", call_id=uuid4().hex) as operation:
            statuses = self._apply_effects(doc, targets=targets)
            operation.complete("completed" if not any(status in ("pending", "deferred") for status in statuses) else "pending",
                               pending_projections=sum(status in ("pending", "deferred") for status in statuses))

    def _apply_effects(self, doc: dict[str, Any], *,
                       targets: tuple[str, ...]) -> list[str]:
        """Apply only selected pending effects; prepare graph payload durably."""
        record = public_record(doc)
        intent = self.journal.read_intent(doc)
        assert intent is not None and intent.get("owner")
        failures: list[Exception] = []

        def save() -> None:
            nonlocal doc
            # Source never changes during application; CAS guards all status writes.
            doc = self.journal.replace(doc, record, intent)

        for name in targets:
            target = intent["targets"][name]
            if target["status"] != "pending":
                continue
            if getattr(self, name + "_store") is None:
                target["status"] = "deferred"
                target["updated_at"] = now()
                save()
                continue
            target["status"] = "running"
            target["attempts"] += 1
            target["updated_at"] = now()
            target.pop("error", None)
            save()
            try:
                if intent["operation"] == "delete":
                    if name == "vector":
                        self.vector_store.delete(record["record_id"])
                    else:
                        self.graph_store.delete_record(record["record_id"])
                elif name == "vector":
                    plan = intent["plan"]
                    metadata = dict(plan.get("vector_metadata") or {})
                    metadata[VECTOR_SOURCE_HASH] = intent["source_hash"]
                    metadata[VECTOR_GENERATION] = intent["generation"]
                    self.vector_store.upsert(record["record_id"], str(plan.get("embedding_text") or ""), metadata)
                else:
                    if "materialized_graph" not in intent:
                        graph = dict(intent["plan"].get("kg_update") or {})
                        if not (graph.get("nodes") or graph.get("relations")):
                            graph = build_research_kg_update(record, profile=self.profile,
                                                             canonical_lookup=self.graph_store)
                        graph_hash = self.journal.content_hash(graph)
                        intent["materialized_graph"] = deepcopy(graph)
                        intent["graph_hash"] = graph_hash
                        # Commit the exact payload before the graph effect. If
                        # this CAS fails, keep the unresolved owner; no effect.
                        # This save must not be treated as a backend error below.
                    else:
                        graph = intent["materialized_graph"]
            except Exception as exc:
                failures.append(exc)
                target["status"] = "failed"
                if name == "vector" or intent["operation"] == "delete":
                    target["effect_unknown"] = True
                target["error"] = f"{type(exc).__name__}: {exc}"[:1000]
                target["updated_at"] = now()
                save()
                continue

            if name == "graph" and intent["operation"] == "upsert":
                save()
                try:
                    self.graph_store.upsert(record, kg_update=deepcopy(graph))
                except Exception as exc:
                    failures.append(exc)
                    target["status"] = "failed"
                    target["effect_unknown"] = True
                    target["error"] = f"{type(exc).__name__}: {exc}"[:1000]
                    target["updated_at"] = now()
                    save()
                    continue
            target["status"] = "completed"
            target["updated_at"] = now()
            save()
        intent["owner"] = None
        save()
        if failures:
            # Preserve the established failure signal, after independent
            # projection targets have had their chance to complete.
            emit("memory.projection_summary", "failed", counts={
                "failed_projections": len(failures),
                "pending_projections": sum(t["status"] in ("pending", "deferred") for t in intent["targets"].values())})
            raise failures[0]
        return [t["status"] for t in intent["targets"].values()]
