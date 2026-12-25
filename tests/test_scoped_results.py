"""Canonical trial identity, tracking uncertainty and archive regression tests."""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import mongomock
import pytest

from core.graph.nodes.store_results import store_results_node
from core.graph.nodes.memory import build_memory_records_for_state
from core.memory.defaults import build_experiment_memory_records, build_pipeline_run_memory_records
from core.results import ExperimentStore, LocalExperimentStore, TrackingStore, tracking_target
from navigator.evidence import lookup


@pytest.fixture
def db(monkeypatch):
    client = mongomock.MongoClient()
    monkeypatch.setattr("core.results.pymongo.MongoClient", lambda *a, **kw: client)
    return client


def sample(origin="abc", revision="def", metric=1):
    return dict(checkpoint_origin_run_id=origin, checkpoint_run_id=revision,
                profile_name="test", research_direction="trial", root_run_family_id="family",
                experiment_results=[dict(experiment_id="same", proposal_name="p", metrics={"accuracy": metric})])


def profile(tmp=None):
    return dict(name="test", pipeline={"steps": ["execute_experiment", "store_results"]},
                storage={"local_results_dir": str(tmp)} if tmp else {})


def test_canonical_before_tracking_and_failure_survives(db, monkeypatch):
    store = ExperimentStore(profile())
    def fail(*args, **kw):
        assert store.recent(1)[0]["metrics"] == {"accuracy": 1}
        assert store.recent(1)[0]["tracking_projection"]["status"] == "running"
        raise TimeoutError("uncertain external effect")
    pub = Mock(side_effect=fail)
    monkeypatch.setattr(TrackingStore, "publish", pub)
    memory = Mock()
    monkeypatch.setattr("core.graph.nodes.store_results.MemoryService.for_profile", lambda _: memory)
    first = store_results_node(sample(), profile())
    assert first["stored_result_ids"] == ["same"]
    saved = store.recent(1)[0]
    assert saved["tracking_projection"]["status"] == "unknown"
    assert saved["metrics"] == {"accuracy": 1}
    assert saved["record_id"] == first["experiment_results"][0]["canonical_record_id"]
    # Retry a resumed revision, but do not dispatch a second possibly-effectful call.
    second = store_results_node(sample(revision="new"), profile())
    assert second["stored_result_ids"] == ["same"]
    assert second["experiment_results"][0]["checkpoint_run_id"] == "def"
    assert pub.call_count == 1
    assert len(store.recent(10)) == 1
    # Changed evidence under the same canonical identity is rejected.
    third = store_results_node(sample(revision="new", metric=9), profile())
    assert not third["stored_result_ids"]
    assert third["experiment_results"][0]["canonical_persistence"] == "rejected"
    assert all(r["object_type"] != "experiment_result" for r in memory.persist_records.call_args.args[0])
    assert store.recent(1)[0]["metrics"] == {"accuracy": 1}


def test_independent_runs_and_legacy_ids(db, monkeypatch):
    store = ExperimentStore(profile())
    prior = store.save({"experiment_id": "same", "metrics": {"accuracy": 0}}, replace=True)
    mock = Mock(return_value="tracked")
    monkeypatch.setattr(TrackingStore, "publish", mock)
    monkeypatch.setattr("core.graph.nodes.store_results.MemoryService.for_profile", lambda _: Mock())
    a = store_results_node(sample(origin="first"), profile())["experiment_results"][0]
    b = store_results_node(sample(origin="second"), profile())["experiment_results"][0]
    assert a["canonical_record_id"] != b["canonical_record_id"]
    assert a["mongo_document_id"] != b["mongo_document_id"] != prior
    assert len(store.recent(10)) == 3
    assert store.get(a["canonical_record_id"])["metrics"] == {"accuracy": 1}
    assert store.get(b["canonical_record_id"])["checkpoint_origin_run_id"] == "second"
    assert mock.call_count == 2
    assert store.save({"experiment_id": "same", "metrics": {"accuracy": 8}}, replace=True) == prior
    assert store.get(a["canonical_record_id"])["metrics"] == {"accuracy": 1}
    assert build_pipeline_run_memory_records(profile(), sample(origin="first"))[0]["record_id"] != build_pipeline_run_memory_records(profile(), sample(origin="second", revision="different"))[0]["record_id"]


@pytest.mark.parametrize("kind", ["mongo", "local"])
def test_concurrent_claim_and_changed_destination(db, tmp_path, kind):
    store = ExperimentStore(profile()) if kind == "mongo" else LocalExperimentStore(profile(), tmp_path)
    dest = tracking_target("server", "experiment")
    row = dict(experiment_id="z", checkpoint_origin_run_id="origin", checkpoint_run_id="run", inserted_at="time", tracking_target=dest)
    def save(_):
        key, _ = store.save_scoped(row)
        return key, store.claim_tracking(key, target=dest)
    with ThreadPoolExecutor(max_workers=8) as executor:
        claims = list(executor.map(save, range(8)))
    assert len({k for k, _ in claims}) == 1
    tokens = [t for _, t in claims if t]
    assert len(tokens) == 1
    key = claims[0][0]
    assert store.claim_tracking(key, target=tracking_target("other", "experiment")) is None
    store.finish_tracking(key, tokens[0], error="TimeoutError")
    assert store.scoped_tracking(key)["tracking_projection"]["status"] == "unknown"
    assert not store.claim_tracking(key, target=dest)
    with pytest.raises(ValueError):
        store.resolve_tracking(key, target=dest, run_id="verified")
    store.resolve_tracking(key, target=dest, run_id="verified", confirm=True)
    assert store.scoped_tracking(key)["mlflow_run_id"] == "verified"


def test_local_legacy_jsonl_resume(tmp_path, monkeypatch):
    pub = Mock(return_value="run")
    monkeypatch.setattr(TrackingStore, "publish", pub)
    prof = profile(tmp_path)
    first = store_results_node(sample(), prof)
    again = store_results_node(sample(revision="another"), prof)
    assert first["stored_result_ids"] == again["stored_result_ids"] == ["same"]
    assert pub.call_count == 1
    assert len((tmp_path / "results.jsonl").read_text().splitlines()) == 1
    assert (tmp_path / "scoped-results.db").exists()
    store = LocalExperimentStore(prof, tmp_path)
    key = first["experiment_results"][0]["canonical_record_id"]
    assert store.inspect(key)["raw_result"]["metrics"] == {"accuracy": 1}
    changed = sample(revision="third")
    changed["experiment_results"][0]["provider_detail"] = "different"
    rejected = store_results_node(changed, prof)
    assert not rejected["stored_result_ids"]
    assert len((tmp_path / "results.jsonl").read_text().splitlines()) == 1


def test_pre_store_memory_not_final_and_explicit_archive_identity():
    state = sample()
    assert not any(r["object_type"] == "experiment_result" for r in build_memory_records_for_state(profile(), state))
    legacy = build_experiment_memory_records(profile(), {"experiment_results": [{"experiment_id": "v1"}]})
    assert legacy[0]["record_id"] == "v1"
    index = {("test", "experiment_id", "shared"): {"a": 1, "b": 2},
             ("test", "proposal_name", "p"): {"a": 1}}
    assert lookup(index, "test", {"experiment_id": "shared", "proposal_name": "p"}) is None
    assert lookup(index, "test", {"checkpoint_run_id": "missing", "proposal_name": "p"}) is None


@pytest.mark.parametrize("kind", ["mongo", "local"])
def test_pre_manifest_accepted_result_resumes_without_identity_change(db, tmp_path, monkeypatch, kind):
    prof = profile(tmp_path if kind == "local" else None)
    publish = Mock(return_value="tracked")
    monkeypatch.setattr(TrackingStore, "publish", publish)
    monkeypatch.setattr("core.graph.nodes.store_results.MemoryService.for_profile", lambda _: Mock())
    state = sample()
    first = store_results_node(state, prof)
    accepted = first["experiment_results"][0]
    key = accepted["canonical_record_id"]
    # Phase5 accepted trial had no capture. Phase6 observes a legacy artifact;
    # that observation must not overwrite the historical execution record.
    from researcher.reproducibility import capture_manifest
    trial = capture_manifest(scope="trial", config={}, root=tmp_path, providers={})
    resumed = {**sample(revision="new"), "trial_reproducibility":[
        {"index":0,"identity_hash":"identity","observation_hash":"observation","manifest":trial}]}
    second = store_results_node(resumed, prof)
    assert second["stored_result_ids"] == ["same"]
    assert second["experiment_results"][0]["canonical_record_id"] == key
    store = LocalExperimentStore(prof,tmp_path) if kind == "local" else ExperimentStore(prof)
    saved = store.inspect(key) if kind == "local" else store.get(key)
    assert "framework_reproducibility" not in saved
    assert publish.call_count == 1
