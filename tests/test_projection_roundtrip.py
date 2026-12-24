"""Exercise the graph-to-memory path without running remote services."""

import hashlib
from unittest.mock import MagicMock, Mock

import mongomock
import pytest

from core.artifacts.store import (
    ArtifactStore,
    FilesystemArtifactBackend,
    MongoArtifactMetadataStore,
    S3ArtifactBackend,
)
from core.maintenance.orphans import OrphanCleanupService, _aggregate_results
from core.memory import defaults, research_kg
from core.memory.backends import (
    ChromaMemoryVectorStore,
    MongoMemoryDocumentStore,
    Neo4jMemoryGraphStore,
    NoopMemoryGraphStore,
)
from core.memory.service import MemoryService


@pytest.fixture
def stores(tmp_path):
    client = mongomock.MongoClient()
    docs = MongoMemoryDocumentStore("", "db", client=client, domain="alpha")
    metadata = MongoArtifactMetadataStore("", "db", client=client)
    return docs, ArtifactStore(metadata, FilesystemArtifactBackend(tmp_path / "files"))


@pytest.fixture
def research_state():
    proposal = dict(
        name="signal",
        hypothesis="A moving average reduces noise",
        detector="signal",
        dataset="train",
        method_family="averaging",
        description="Smooth observations",
        rationale="Reduce variance",
    )
    trial = dict(
        proposal_name="signal",
        experiment_id="exp",
        class_name="Filter",
        metrics={"accuracy": 0.96},
        status="completed",
        passed=True,
        script_path="method.py",
        plan="measure variance",
        code="pass",
    )
    paper = dict(
        title="Methods",
        url="https://example.org",
        artifact_id="paper",
        summary="Smooth noise",
        source="paper",
        text="averages",
        abstract="noise",
    )
    analysis = dict(
        assessment="Improved",
        hypothesis_supported=True,
        lessons=["Use smoothing"],
        key_features=["mean"],
        limitations=["small sample"],
    )
    return dict(
        profile_name="alpha",
        research_direction="Can smoothing improve accuracy?",
        campaign_id="camp",
        campaign_title="Study",
        campaign_variant_id="a",
        campaign_variant_title="A",
        root_run_family_id="family",
        source_next_step_record_id="next",
        source_next_step_title="Extend",
        source_proposal_seed_record_id="seed",
        source_proposal_seed_title="Initial",
        research_summary="Averages work",
        research_papers=[paper],
        paper_digests=[paper],
        research_artifacts=[paper],
        ideas=[proposal],
        refined_ideas=[proposal],
        proposals=[proposal],
        implementation_plans=[trial],
        implementations=[trial],
        validation_results=[trial],
        experiment_artifacts=[trial],
        models=[trial],
        experiment_results=[trial],
        next_steps=[dict(title="Repeat", description="more data")],
        evaluation_summary=dict(
            summary="Works", best_proposal="signal", per_proposal_analysis={"signal": analysis}
        ),
    )


def test_projection(stores, research_state):
    docs, _ = stores
    profile = dict(name="alpha", evaluation=dict(primary_metric="accuracy", thresholds={"accuracy": 0.8}))
    records = defaults.build_core_memory_records(profile, research_state)
    assert len(records) >= 10
    vector = ChromaMemoryVectorStore("alpha", store=Mock())
    graph = NoopMemoryGraphStore()
    service = MemoryService(document_store=docs, vector_store=vector, graph_store=graph, profile=profile)
    service.persist_records(records)
    assert len(service.query(domain="alpha", include_blobs=True)) == len(records)
    assert vector.store.upsert.call_count == len(records)
    for rec in records:
        assert docs.get(rec["record_id"])["title"] == rec["title"]
        assert defaults.default_memory_record_to_artifact(rec, source_name="history", distance=0.1)
    result = service.query(object_type="experiment_result")[0]["record"]
    update = research_kg.build_research_kg_update(result, profile=profile)
    assert update["nodes"] and update["relations"]
    assert not research_kg.build_research_kg_update(result, profile={"knowledge_graph": {"enabled": False}})[
        "nodes"
    ]
    vector.store.query_similar.return_value = [
        dict(id=result["record_id"], distance=0.1, document="x", metadata={})
    ]
    assert (
        service.query(query="test", domain="alpha", include_blobs=True)[0]["record"]["record_id"]
        == result["record_id"]
    )
    assert not service.query(query="test", domain="other")
    driver = MagicMock()
    session = driver.session.return_value.__enter__.return_value
    tx = MagicMock()
    session.execute_read.side_effect = session.execute_write.side_effect = lambda fn, *args: fn(tx, *args)
    db = Neo4jMemoryGraphStore("", "", "", driver=driver)
    db.upsert(result, kg_update=update)
    assert tx.run.called
    for backend in (db, graph):
        assert not backend.query(node_type="method")
        assert not backend.query(edge_type="uses")
        assert not backend.list_candidates(domain="alpha", node_type="method")
        assert not backend.list_record_ids(domain="alpha")
        backend.delete_record("x")
        backend.prune_orphan_entities()
        backend.reset(domain="alpha")
    db.close()
    driver.close.assert_called_once()


def test_artifact_cleanup_is_scoped(stores, tmp_path):
    docs, store = stores
    src = tmp_path / "model.txt"
    src.write_text("result")
    saved = store.store_file(src, artifact_type="model", profile_name="alpha")
    assert saved["sha256"] == hashlib.sha256(b"result").hexdigest()
    keep = store.store_json({"id": 1}, artifact_type="run", profile_name="alpha")
    other = store.store_json({"id": 2}, artifact_type="run", profile_name="beta")
    assert len(store.find({"profile_name": "alpha"})) == 2
    docs.upsert(dict(domain="alpha", record_id="live", blob_refs=[keep]))
    vector, graph = Mock(), Mock()
    vector.list_ids.return_value = graph.list_record_ids.return_value = ["live", "old"]
    cleanup = OrphanCleanupService("alpha", {}, docs, vector, graph, store.metadata_store, store.backend, canonical_artifact_ids=set)
    scan = cleanup.scan()
    assert scan["orphans"]["artifact_storage_keys"] == [saved["storage_key"]]
    assert _aggregate_results([scan], mode="scan")["totals"]["orphan_chroma_records"] == 1
    cleanup.delete()
    vector.delete.assert_called_once_with("old")
    graph.delete_record.assert_called_once_with("old")
    assert not store.get(saved["artifact_id"])
    for item in (keep, other):
        assert store.get(item["artifact_id"])
        assert item["storage_key"] in store.backend.list_keys()


def test_object_store_paging(stores, tmp_path):
    _, local = stores
    client = Mock()
    backend = S3ArtifactBackend("bucket", prefix="runs", client=client)
    store = ArtifactStore(local.metadata_store, backend)
    item = store.store_json({"a": 1}, artifact_type="run")
    key = item["storage_key"]
    assert key.startswith("runs/") and client.put_object.call_args.kwargs["Key"] == key
    src = tmp_path / "f.txt"
    src.write_text("data")
    assert store.store_file(src, artifact_type="log")["uri"].startswith("https://bucket.s3.amazonaws.com/")
    client.list_objects_v2.side_effect = [
        dict(Contents=[{"Key": key}], IsTruncated=True, NextContinuationToken="more"),
        dict(Contents=[{"Key": "b"}], IsTruncated=False),
    ]
    assert backend.list_keys() == [key, "b"]
    backend.delete(key)
    client.delete_object.assert_called_once_with(Bucket="bucket", Key=key)


def test_graph_queries_ignore_detached_nodes_without_deleting_shared_entities():
    # A replacement/deletion may detach an entity. Both retrieval paths must
    # exclude the orphan while retaining relation-only endpoints; legacy
    # record projections are accepted regardless of the record's domain.
    tx = Mock()
    endpoint = {"canonical_id": "relation-only", "record_ids": []}
    tx.run.return_value = [{"item": endpoint}]
    for lookup, params in (
        (Neo4jMemoryGraphStore._query_nodes,
         {"node_type": "dataset", "node_key": None, "edge_type": None, "limit": 10}),
        (Neo4jMemoryGraphStore._list_candidates,
         {"domain": "alpha", "node_type": "dataset", "limit": 10}),
    ):
        assert lookup(tx, params) == [endpoint]
        query, *_ = tx.run.call_args.args
        assert "EXISTS { MATCH (:ResearchKGRecord)-[:PROJECTS_NODE]->(node) }" in query
        assert "OR EXISTS { MATCH (node)-[:KG_RELATION]-() }" in query
        assert "DELETE" not in query
        assert tx.run.call_args.kwargs == params
