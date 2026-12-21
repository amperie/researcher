import json
from unittest.mock import Mock

import pytest
from core.memory import defaults, research_kg as kg
from core.memory.service import MemoryService
from core.memory.backends import NoopMemoryGraphStore
from tests.test_projection_roundtrip import stores, research_state


def test_reuse_requires_valid_document_and_blobs(stores, tmp_path):
    docs, _ = stores
    spec = dict(reusable=True, object_type="features", fingerprint_fields=["source.id"])
    profile = dict(name="alpha", memory=dict(objects=[{}, spec]))
    memory = MemoryService(
        profile=profile, document_store=docs, vector_store=Mock(), graph_store=NoopMemoryGraphStore()
    )
    payload = dict(source={"id": "1"}, note="run")
    fp = memory.fingerprint_for_spec(spec, payload)
    assert fp == memory.fingerprint_for_spec(spec, dict(payload, note="different"))
    assert fp != memory.fingerprint_for_spec({}, payload)
    args = dict(domain="alpha", object_type="features", fingerprint=fp)
    assert not memory.find_reusable(**args)["reusable"]
    path = tmp_path / "input"
    record = memory.emit(
        profile=profile,
        object_type="features",
        payload=payload,
        object_key="dataset",
        metadata={"status": "ready"},
        tags=["ready"],
        blob_refs=[{}, dict(name="input", uri=str(path)), dict(name="remote", uri="s3://bucket/blob")],
    )
    assert not memory.find_reusable(**args, required_blob_names=["input"])["reusable"]
    path.write_text("sample")
    assert memory.find_reusable_for_profile(profile, object_type="features", fingerprint=fp)["reusable"]
    assert memory.query(tags=["ready"], fingerprint=fp, include_blobs=True)
    assert memory.repair_projections() == 1
    assert memory.rebuild_graph_from_documents() == 1
    assert memory.graph_query(node_type="test") == []
    for validity in ({"reusable": False}, {"status": "stale"}):
        docs.upsert(dict(record, validity=validity))
        assert not memory.find_reusable(**args)["reusable"]
    assert len(defaults.dedupe_memory_records([record, record, {}])) == 1


def test_vector_only_filters():
    vector = Mock()
    vector.query_similar.return_value = [
        dict(id="r", document="test", distance=0.2, metadata=dict(domain="alpha", kind="idea"))
    ]
    docs = Mock()
    docs.get.side_effect = RuntimeError("unreachable")
    svc = MemoryService(document_store=docs, vector_store=vector)
    assert svc.search("test", filters={"domain": {"$in": ["alpha"]}})
    for filters in [
        {"kind": {"$in": ["another"]}},
        {"metadata.tags": {"$all": ["absent"]}},
        {"bad.field": 1},
    ]:
        assert not svc.search("test", filters=filters)
    assert not svc.graph_query()
    assert not svc.rebuild_graph_from_documents()


def test_detailed_graph(research_state):
    profile = dict(name="alpha", evaluation=dict(primary_metric="accuracy", thresholds={"accuracy": 0.8}))
    research_state["experiment_results"][0]["proposal"] = research_state["proposals"][0]
    analysis = dict(
        proposal_name="signal",
        interpretation="smoothing helps",
        assessment="positive",
        key_features=["mean"],
        hypothesis_supported=True,
    )
    research_state["evaluation_summary"]["llm_analysis"] = dict(per_proposal=[analysis])
    (record,) = defaults.build_experiment_memory_records(profile, research_state)
    record["metadata"].update(analysis, limitations="small data")
    defaults.default_memory_record_to_artifact(record, source_name="results", distance=0.1)
    defaults.default_memory_projection(record)
    update = kg.build_research_kg_update(record, profile=profile)
    kinds = {n["node_type"] for n in update["nodes"]}
    assert {"Dataset", "Finding", "Method", "Limitation"} <= kinds
    ids = {n["canonical_id"] for n in update["nodes"]}
    assert len(ids) == len(update["nodes"])


@pytest.mark.parametrize(
    "action,confidence,expected",
    [
        ("match", 0.95, "llm_match"),
        ("match", 0.1, "deterministic"),
        ("match", "bad", "deterministic"),
        ("match", 2, "deterministic"),
        ("new", 0.9, "llm_new"),
    ],
)
def test_canonical_match(monkeypatch, action, confidence, expected):
    lookup = Mock()
    lookup.list_candidates.return_value = [
        kg.GraphCanonicalCandidate("prior", "mean smoothing model", [], {})
    ]
    llm = Mock()
    llm.invoke.return_value.content = json.dumps(
        dict(action=action, confidence=confidence, match_id="prior", display_name="Average")
    )
    monkeypatch.setattr(kg, "get_llm", lambda **kw: llm)
    args = dict(
        node_type="Method",
        raw_name="mean smoothing",
        properties={},
        domain="alpha",
        profile=dict(llm={"enabled": True}),
        canonical_lookup=lookup,
    )
    result = kg.canonicalize_concept(**args)
    assert result["strategy"] == expected
    if expected == "deterministic":
        lookup.list_candidates.return_value[0].canonical_id = result["canonical_id"]
        assert kg.canonicalize_concept(**args)["matched_existing_id"] == result["canonical_id"]


def test_lower_error_is_better():
    profile = dict(
        evaluation=dict(primary_metric="mae", thresholds={"mae": 0.1}),
        knowledge_graph=dict(metrics=dict(mae={"direction": "lower_is_better"})),
    )
    cfg = kg.knowledge_graph_config(profile)
    for value, success in [(0.1, True), (0.02, True), (0.6, False)]:
        assert kg._supports_hypothesis({}, {"mae": value}, profile) == success
        assert bool(kg._metric_bands_for_value("mae", value, cfg)) == success
    assert not kg._supports_hypothesis({}, {}, profile)
    assert not kg._supports_hypothesis({}, {"mae": "missing"}, profile)
