"""Projection journal regression tests: disposable Mongo and in-memory sinks."""
from __future__ import annotations

from copy import deepcopy
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import Mock

import mongomock
import pytest

from core.memory.backends import MongoMemoryDocumentStore
from core.memory.projection_journal import ProjectionConflict, ProjectionPending, public_record
from core.memory.projections import VECTOR_SOURCE_HASH, VECTOR_GENERATION
from core.memory.service import MemoryService


class Vector:
    def __init__(self):
        self.records = {}
        self.calls = []
        self.fail_upsert = False
        self.fail_delete = False
        self.before_upsert = lambda: None

    def upsert(self, rid, document, metadata):
        self.before_upsert()
        self.calls.append(("upsert", rid))
        if self.fail_upsert:
            raise OSError("vector offline")
        self.records[rid] = {"id": rid, "document": document, "metadata": deepcopy(metadata)}

    def delete(self, rid):
        self.calls.append(("delete", rid))
        if self.fail_delete:
            raise OSError("vector delete offline")
        self.records.pop(rid, None)

    def query_similar(self, text, n_results):
        return list(self.records.values())[:n_results]


class Graph:
    def __init__(self):
        self.records = {}
        self.calls = []
        self.fail_upsert = False
        self.fail_delete = False

    def upsert(self, record, *, kg_update):
        rid = record["record_id"]
        self.calls.append(("upsert", rid))
        if self.fail_upsert:
            raise OSError("graph offline")
        self.records[rid] = deepcopy(kg_update)

    def delete_record(self, rid):
        self.calls.append(("delete", rid))
        if self.fail_delete:
            raise OSError("graph delete offline")
        self.records.pop(rid, None)

    def list_candidates(self, **kwargs):
        return []

    def reset(self, *, domain):
        self.calls.append(("reset", domain))
        self.records.clear()

    def query(self, **kwargs):
        return [{"record_id": rid} for rid in self.records]


def record(rid="r", **kwargs):
    return {"domain": "alpha", "record_id": rid, "kind": "idea", "summary": "sample", **kwargs}


PLAN = {
    "embedding_text": "custom embedding",
    "vector_metadata": {"custom": "value", "domain": "alpha"},
    "kg_update": {"nodes": [{"node_type": "custom", "canonical_id": "alpha:kept"}], "relations": []},
}


@pytest.fixture
def runtime():
    client = mongomock.MongoClient()
    vector, graph = Vector(), Graph()

    def fresh(*, graph_store=graph):
        docs = MongoMemoryDocumentStore("", "db", client=client, domain="alpha")
        return MemoryService(document_store=docs, vector_store=vector, graph_store=graph_store,
                             profile={"name": "alpha", "knowledge_graph": {"enabled": False}})

    return SimpleNamespace(vector=vector, graph=graph, fresh=fresh, svc=fresh())


def test_canonical_first_independent_errors_and_restart(runtime):
    svc, vec, graph = runtime.svc, runtime.vector, runtime.graph
    vec.before_upsert = lambda: (
        svc.document_store.get("r") is not None and
        svc.projection_status("r")["targets"]["vector"]["status"] == "running"
    ) or pytest.fail("canonical/intent missing before effect")
    vec.fail_upsert = True
    with pytest.raises(OSError, match="vector offline"):
        svc.persist_record(record(), projection=PLAN)
    before = svc.projection_status("r")
    assert before["targets"]["vector"]["status"] == "failed"
    assert before["targets"]["graph"]["status"] == "completed"
    assert graph.records["r"] == PLAN["kg_update"]
    assert svc.document_store.get("r")["summary"] == "sample"
    assert "_researcher_projection" not in svc.document_store.get("r")
    assert svc.query()[0]["record_source"] == "canonical"

    svc = runtime.fresh()
    with pytest.raises(ProjectionConflict):
        svc.persist_record(record(), projection=PLAN)
    assert graph.calls == [("upsert", "r")]
    assert svc.reconcile_projections()[0]["action"] == "requires_quiescence"
    assert svc.reconcile_projections(recover_interrupted=True)[0]["action"] == "would_reconcile"
    assert svc.projection_status("r") == before
    vec.fail_upsert = False
    assert svc.reconcile_projections(dry_run=False, recover_interrupted=True)[0]["action"] == "reconciled"
    assert vec.records["r"]["document"] == PLAN["embedding_text"]
    assert vec.records["r"]["metadata"]["custom"] == "value"
    assert graph.calls == [("upsert", "r")]
    assert svc.projection_status("r")["targets"]["vector"]["attempts"] == 2
    assert svc.search("sample")[0]["projection_status"] == "current"
    svc.persist_record(record(), projection=PLAN)
    assert vec.calls == [("upsert", "r"), ("upsert", "r")]


def test_graph_payload_materialized_before_failure_and_replay(runtime, monkeypatch):
    svc, graph = runtime.svc, runtime.graph
    payload = PLAN["kg_update"]
    build = Mock(return_value=payload)
    monkeypatch.setattr("core.memory.projections.build_research_kg_update", build)
    graph.fail_upsert = True
    with pytest.raises(OSError, match="graph offline"):
        svc.persist_record(record())
    assert build.call_count == 1
    assert runtime.vector.calls == [("upsert", "r")]
    assert svc.projection_status("r")["targets"]["graph"]["status"] == "failed"
    graph.fail_upsert = False
    assert runtime.fresh().reconcile_projections(dry_run=False, recover_interrupted=True)[0]["action"] == "reconciled"
    assert graph.records["r"] == payload
    assert build.call_count == 1
    assert runtime.vector.calls == [("upsert", "r")]


def test_owner_fences_concurrent_writer_and_drop(runtime):
    svc, vec = runtime.svc, runtime.vector
    entered, release = Event(), Event()
    errors = []

    def block():
        entered.set()
        assert release.wait(3)

    vec.before_upsert = block

    def write():
        try:
            svc.persist_record(record())
        except Exception as exc:
            errors.append(exc)

    thread = Thread(target=write)
    thread.start()
    assert entered.wait(3)
    try:
        other = runtime.fresh()
        with pytest.raises(ProjectionConflict):
            other.persist_record(record(summary="new"))
        with pytest.raises(ProjectionConflict):
            other.document_store.upsert(record(summary="new"))
        with pytest.raises(ProjectionConflict):
            other.delete_record("r")
        assert other.reconcile_projections(dry_run=False)[0]["action"] == "requires_quiescence"
    finally:
        release.set()
        thread.join(3)
    assert not thread.is_alive() and not errors
    assert svc.document_store.get("r")["summary"] == "sample"


def test_crash_after_vector_effect_is_recoverable_only_explicitly(runtime):
    svc, vec = runtime.svc, runtime.vector

    def terminate(rid, document, metadata):
        vec.records[rid] = {"id": rid, "document": document, "metadata": deepcopy(metadata)}
        raise SystemExit("interrupted after effect")

    original = vec.upsert
    vec.upsert = terminate
    with pytest.raises(SystemExit):
        svc.persist_record(record())
    interrupted = svc.projection_status("r")
    assert interrupted["interrupted"]
    assert interrupted["targets"]["vector"]["status"] == "running"
    svc = runtime.fresh()
    assert svc.reconcile_projections(dry_run=False)[0]["action"] == "requires_quiescence"
    assert svc.reconcile_projections(recover_interrupted=True)[0]["action"] == "would_reconcile"
    vec.upsert = original
    assert svc.reconcile_projections(dry_run=False, recover_interrupted=True)[0]["action"] == "reconciled"
    assert svc.projection_status("r")["targets"]["vector"]["attempts"] == 2
    assert not svc.projection_status("r")["interrupted"]
    assert len(vec.records) == 1


def test_failed_old_generation_is_not_replayed_after_new_source(runtime):
    svc, vec = runtime.svc, runtime.vector
    svc.persist_record(record(summary="old"))
    old = svc.projection_status("r")
    vec.fail_upsert = True
    with pytest.raises(OSError):
        svc.persist_record(record(summary="new"))
    fresh = svc.projection_status("r")
    assert old["generation"] != fresh["generation"]
    assert old["source_hash"] != fresh["source_hash"]
    assert not svc.search("old")
    hit = svc.search("old", include_stale=True)[0]
    assert hit["record"]["summary"] == "new" and hit["projection_status"] == "stale"
    assert hit["vector_metadata"][VECTOR_SOURCE_HASH] == old["source_hash"]
    vec.fail_upsert = False
    with pytest.raises(ProjectionConflict):
        svc.persist_record(record(summary="newest"))
    assert svc.reconcile_projections(dry_run=False, recover_interrupted=True)[0]["action"] == "reconciled"
    svc.persist_record(record(summary="newest"))
    assert svc.reconcile_projections(dry_run=False) == []
    assert vec.records["r"]["document"] == "newest"


def test_tombstone_retains_evidence_and_does_not_resurrect(runtime):
    svc, vec, graph = runtime.svc, runtime.vector, runtime.graph
    svc.persist_record(record())
    vec.fail_delete = True
    with pytest.raises(OSError, match="delete offline"):
        svc.delete_record("r")
    assert not svc.document_store.get("r")
    assert not svc.find_records({})
    assert svc.search("sample") == []
    assert graph.records == {}
    tombstone = svc.projection_status("r")
    assert tombstone["operation"] == "delete"
    assert tombstone["targets"]["vector"]["status"] == "failed"
    assert public_record(svc._journal.snapshot("r"))["summary"] == "sample"
    with pytest.raises(ProjectionConflict):
        svc.persist_record(record())
    with pytest.raises(ProjectionConflict):
        svc.document_store.upsert(record())
    with pytest.raises(ProjectionPending):
        svc.delete_record("r")
    vec.fail_delete = False
    svc = runtime.fresh()
    assert svc.reconcile_projections(dry_run=False, recover_interrupted=True)[0]["action"] == "reconciled"
    assert vec.records == {}
    assert svc.delete_record("r")
    assert svc.reconcile_projections(dry_run=False) == []


def test_old_records_and_direct_document_writes_remain_compatible(runtime):
    svc = runtime.svc
    old_id = svc.document_store.collection.insert_one(record()).inserted_id
    assert svc.document_store.get("r") == record()
    assert svc.projection_status("r")["status"] == "legacy"
    assert svc.reconcile_projections() == []
    assert svc.reconcile_projections(include_legacy=True)[0]["action"] == "would_reconcile"
    assert svc.document_store.collection.find_one({"record_id": "r"})["_id"] == old_id
    assert svc.repair_projections() == 1
    assert svc.document_store.get("r") == record()
    assert svc.document_store.collection.find_one({"record_id": "r"})["_id"] == old_id
    svc.document_store.upsert(record(summary="direct update"))
    assert svc.projection_status("r")["status"] == "legacy"
    assert svc.document_store.get("r")["summary"] == "direct update"


def test_custom_document_store_keeps_old_three_method_protocol():
    class LegacyStore:
        def __init__(self):
            self.records = {}
        def get(self, rid):
            return self.records.get(rid)
        def find(self, filters, limit=50):
            return list(self.records.values())[:limit]
        def upsert(self, record):
            self.records[record["record_id"]] = record

    docs, vec = LegacyStore(), Vector()
    svc = MemoryService(document_store=docs, vector_store=vec)
    svc.persist_record(record(), projection=PLAN)
    assert vec.records["r"]["metadata"] == PLAN["vector_metadata"]
    assert svc.repair_projections() == 1
    with pytest.raises(NotImplementedError):
        svc.reconcile_projections()
    with pytest.raises(NotImplementedError):
        svc.delete_record("r")


def test_projection_search_bounded_filtering_and_fallback(runtime):
    svc, vec = runtime.svc, runtime.vector
    for i in range(5):
        svc.persist_record(record(str(i), kind="artifact" if i < 3 else "wanted"))
    hits = svc.search("sample", n_results=2, filters={"kind": "wanted"})
    assert [h["record"]["record_id"] for h in hits] == ["3", "4"]
    assert all(h["projection_status"] == "current" for h in hits)
    svc.document_store.collection.delete_one({"record_id": "3"})
    fallback = next(h for h in svc.search("sample") if h["record"]["record_id"] == "3")
    assert fallback["record_source"] == "vector_fallback_missing"
    assert fallback["projection_status"] == "unverified"


def test_disabled_chroma_defers_only_vector_and_can_be_repaired(runtime, monkeypatch):
    from core.memory.backends import ChromaMemoryVectorStore

    monkeypatch.setenv("RESEARCHER_DISABLE_CHROMA", "1")
    svc = MemoryService(document_store=runtime.svc.document_store,
                        vector_store=ChromaMemoryVectorStore(store=Mock()),
                        graph_store=runtime.graph, profile={"name": "alpha"})
    svc.persist_record(record(), projection=PLAN)
    targets = svc.projection_status("r")["targets"]
    assert targets["vector"]["status"] == "deferred"
    assert targets["graph"]["status"] == "completed"
    assert svc.reconcile_projections(dry_run=False) == []
    assert runtime.fresh().reconcile_projections(dry_run=False)[0]["action"] == "reconciled"
    assert runtime.vector.calls == [("upsert", "r")]


def test_no_graph_adapter_deferred_target_then_repaired(runtime):
    svc = runtime.fresh(graph_store=None)
    svc.persist_record(record(), projection=PLAN)
    assert svc.projection_status("r")["targets"]["graph"]["status"] == "deferred"
    assert svc.reconcile_projections(dry_run=False) == []
    svc = runtime.fresh()
    assert svc.reconcile_projections(dry_run=False)[0]["action"] == "reconciled"
    assert runtime.graph.records["r"] == PLAN["kg_update"]
    assert runtime.vector.calls == [("upsert", "r")]


def test_unknown_version_or_content_mutation_fails_closed(runtime):
    svc = runtime.svc
    svc.persist_record(record(), projection=PLAN)
    svc.document_store.collection.update_one({"record_id": "r"},
                                          {"$set": {"summary": "out-of-band mutation"}})
    assert svc.reconcile_projections(dry_run=False, rebuild_completed=True)[0]["action"] == "failed"
    assert svc.search("sample")[0]["projection_status"] == "unverified"
    with pytest.raises(ProjectionConflict):
        svc.persist_record(record())
    svc.document_store.collection.update_one({"record_id": "r"},
                                          {"$set": {"_researcher_projection.version": 999}})
    assert svc.reconcile_projections(dry_run=False)[0]["action"] == "failed"

def test_pending_repair_not_starved_by_completed_prefix(runtime):
    svc, vec = runtime.svc, runtime.vector
    for i in range(4):
        svc.persist_record(record(f"a{i}"))
    vec.fail_upsert = True
    with pytest.raises(OSError):
        svc.persist_record(record("z"))
    assert svc.reconcile_projections(limit=1)[0]["record_id"] == "z"


def test_default_graph_rebuild_is_non_destructive_and_reset_requires_whole_scope(runtime):
    svc, graph = runtime.svc, runtime.graph
    svc.persist_record(record("a"), projection=PLAN)
    svc.persist_record(record("b"), projection=PLAN)
    assert svc.rebuild_graph_from_documents({"record_id": "a"}, limit=1) == 1
    assert not any(op == "reset" for op, _ in graph.calls)
    assert set(graph.records) == {"a", "b"}
    assert graph.records["a"] == PLAN["kg_update"]
    with pytest.raises(ValueError, match="entire"):
        svc.rebuild_graph_from_documents({"record_id": "a"}, confirm_quiescent=True)
    with pytest.raises(ProjectionConflict, match="truncate"):
        svc.rebuild_graph_from_documents(limit=1, confirm_quiescent=True)
    assert not any(op == "reset" for op, _ in graph.calls)
    assert svc.rebuild_graph_from_documents(confirm_quiescent=True) == 2
    assert ("reset", "alpha") in graph.calls
    assert set(graph.records) == {"a", "b"}
    assert graph.records["b"] == PLAN["kg_update"]
    assert svc.projection_status("a")["targets"]["graph"]["status"] == "completed"


def test_destination_change_cannot_silently_replay(runtime):
    svc = runtime.svc
    svc.persist_record(record())
    class OtherVector(Vector):
        @property
        def projection_identity(self):
            return "different-collection"
    other_vector = OtherVector()
    other = MemoryService(document_store=svc.document_store, vector_store=other_vector,
                          graph_store=runtime.graph)
    with pytest.raises(ProjectionConflict, match="destination changed"):
        other.persist_record(record())
    assert other.reconcile_projections(dry_run=False, rebuild_completed=True)[0]["action"] == "failed"
    assert not other_vector.calls


def test_foreign_domain_semantic_hit_not_hydrated_as_local(runtime):
    svc, vec = runtime.svc, runtime.vector
    svc.persist_record(record())
    vec.records["r"]["metadata"]["domain"] = "another"
    assert svc.search("sample") == []


def test_scoped_legacy_experiment_id_alias_read_only_and_ambiguity(runtime):
    svc = runtime.svc
    first = record("scoped:1", object_type="experiment_result", metadata={"experiment_id": "raw"})
    svc.persist_record(first)
    assert svc.document_store.get("raw")["record_id"] == "scoped:1"
    assert svc.delete_record("raw") is False
    assert svc.projection_status("raw") is None
    svc.persist_record(record("scoped:2", object_type="experiment_result", metadata={"experiment_id": "raw"}))
    assert svc.document_store.get("raw") is None
    svc.delete_record("scoped:2")
    assert svc.document_store.get("raw") is None
    svc.persist_record(record("raw", object_type="experiment_result", metadata={"experiment_id": "other"}))
    assert svc.document_store.get("raw")["record_id"] == "raw"
    svc.delete_record("raw")
    assert svc.document_store.get("raw") is None


def test_graph_tombstone_excluded_if_delete_projection_failed(runtime):
    svc, graph = runtime.svc, runtime.graph
    svc.persist_record(record())
    graph.fail_delete = True
    with pytest.raises(OSError):
        svc.delete_record("r")
    assert graph.records
    assert svc.graph_query() == []


def test_noop_graph_can_be_enabled_later(runtime):
    from core.memory.backends import NoopMemoryGraphStore
    svc = runtime.fresh(graph_store=NoopMemoryGraphStore())
    svc.persist_record(record(), projection=PLAN)
    assert svc.projection_status("r")["targets"]["graph"]["status"] == "deferred"
    real = runtime.fresh()
    assert real.reconcile_projections(dry_run=False)[0]["action"] == "reconciled"
    assert runtime.graph.records["r"] == PLAN["kg_update"]


def test_batch_persists_later_canonical_records_on_first_projection_failure(runtime):
    svc, vec = runtime.svc, runtime.vector
    original = vec.upsert

    def fail_first(rid, document, metadata):
        if rid == "first":
            raise OSError("first projection failed")
        original(rid, document, metadata)

    vec.upsert = fail_first
    with pytest.raises(OSError, match="first projection failed"):
        svc.persist_records([record("first"), record("second")])
    assert svc.document_store.get("first")
    assert svc.document_store.get("second")
    assert svc.projection_status("first")["targets"]["vector"]["status"] == "failed"
    assert svc.projection_status("second")["targets"]["vector"]["status"] == "completed"


def test_ambiguous_historical_records_are_not_replayed(runtime):
    svc = runtime.svc
    svc.document_store.collection.insert_many([record(summary="one"), record(summary="two")])
    with pytest.raises(ProjectionConflict, match="Duplicate historical"):
        svc.persist_record(record())
    results = svc.reconcile_projections(dry_run=False, include_legacy=True)
    assert all(row["action"] == "failed" for row in results)
    assert not runtime.vector.calls and not runtime.graph.calls


def test_direct_canonical_change_does_not_relabel_managed_stale_hit_as_legacy(runtime):
    svc = runtime.svc
    svc.persist_record(record())
    svc.document_store.upsert(record(summary="new"))
    assert not svc.search("sample")
    assert svc.search("sample", include_stale=True)[0]["projection_status"] == "stale"
