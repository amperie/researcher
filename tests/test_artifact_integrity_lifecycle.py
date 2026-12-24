"""Disposable artifact byte, metadata and maintenance failure boundaries."""
import hashlib
import io
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import mongomock
import pytest

from core.artifacts.spool import ArtifactSpool
from core.artifacts.store import (
    ArtifactCatalog, ArtifactStore, FilesystemArtifactBackend, MongoArtifactMetadataStore,
    S3ArtifactBackend, _artifact_location,
)
from core.maintenance.orphans import OrphanCleanupService


class CountingBackend(FilesystemArtifactBackend):
    down = False
    writes = 0

    def put_file(self, src, key):
        if self.down:
            raise OSError("storage outage")
        self.writes += 1
        return super().put_file(src, key)


@pytest.fixture
def store(tmp_path):
    return ArtifactStore(
        MongoArtifactMetadataStore("mongodb://fixture", "db", client=mongomock.MongoClient()),
        CountingBackend(tmp_path / "objects"),
        ArtifactSpool(tmp_path / "spool"),
    )


def publish(store):
    return store.store_json({"evidence": True}, artifact_type="evaluation", profile_name="test", proposal_name="proposal")


def test_pending_resolution_receipt_and_scope(store, monkeypatch):
    store.backend.down = True
    reference = publish(store)
    old_uri = reference["uri"]
    assert reference["upload_status"] == "pending"
    assert store.verify(reference)["status"] == "pending"
    assert store.pending_projections()[0]["attempts"] == 1
    assert store.flush_pending(dry_run=True)[0]["status"] == "failed"
    assert store.flush_pending(respect_backoff=True) == []
    assert store.pending_projections()[0]["attempts"] == 1
    store.backend.down = False
    assert store.flush_pending() == []
    assert store.pending_projections() == []
    resolved = store.resolve(reference)
    assert resolved["evidence_source"] == "canonical_metadata"
    assert resolved["uri"] != old_uri
    assert reference["uri"] == old_uri
    assert store.verify(reference)["status"] == "verified"
    assert ArtifactCatalog._lookup(store.metadata_store, {"name": "test"}, [reference], "proposal", spool=store.spool)[0]["uri"] == resolved["uri"]
    assert ArtifactCatalog._lookup(store.metadata_store, {"name": "other"}, [reference], "", spool=store.spool) == []
    with monkeypatch.context() as m:
        m.setattr(store.metadata_store, "get", Mock(side_effect=OSError("registry outage")))
        assert store.resolve(reference)["evidence_source"] == "spool_receipt"
    store.metadata_store.delete(reference["artifact_id"])
    assert store.resolve(reference)["uri"] == ""  # Known miss: do not resurrect.
    assert store.resolve(reference)["cached_uri"] == old_uri


def test_metadata_lost_acknowledgement_is_not_downgraded_or_reuploaded(store, monkeypatch):
    put = store.metadata_store.put
    def commit_and_raise(record):
        put(record)
        raise OSError("acknowledgement lost")
    monkeypatch.setattr(store.metadata_store, "put", commit_and_raise)
    reference = publish(store)
    assert reference["upload_status"] == "pending"
    assert store.metadata_store.get(reference["artifact_id"])["upload_status"] == "uploaded"
    assert store.backend.writes == 1
    assert store.pending_projections()[0]["status"] == "failed"
    monkeypatch.setattr(store.metadata_store, "put", put)
    assert store.flush_pending() == []
    assert store.backend.writes == 1
    assert store.resolve(reference)["upload_status"] == "uploaded"


def test_two_flushers_and_duplicate_stage_share_one_identity(store):
    payload = b"evidence"
    record = {"artifact_id": "stable", "sha256": hashlib.sha256(payload).hexdigest(),
              "size_bytes": len(payload), "storage_key": "test/evaluation/stable/file"}
    target = store._destination()
    folder = store.spool.stage(record["storage_key"], record, data=payload, target=target)
    def deliver():
        return store.spool.deliver(folder, store.backend, store.metadata_store, _artifact_location, target=target)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = list(pool.map(lambda _: deliver(), range(2)))
    assert a == b
    assert store.backend.writes == 1
    assert not folder.exists()
    assert store.spool.stage(record["storage_key"], record, data=payload, target=target) == folder
    assert deliver() == a
    assert store.backend.writes == 1
    with pytest.raises(ValueError, match="different evidence"):
        store.spool.stage(record["storage_key"], {**record, "size_bytes": 1}, data=payload, target=target)


def test_wrong_destination_cannot_replay_pending(store, tmp_path):
    store.backend.down = True
    reference = publish(store)
    other = ArtifactStore(store.metadata_store, CountingBackend(tmp_path / "other"), store.spool)
    assert "destination changed" in other.flush_pending()[0]
    assert other.backend.writes == 0
    assert store.spool.resolve(reference["artifact_id"])["upload_status"] == "pending"
    store.backend.down = False
    assert store.flush_pending() == []
    assert store.backend.writes == 1


def test_digest_verification_detects_corrupt_missing_and_changed_root(store, tmp_path):
    reference = publish(store)
    assert store.verify(reference)["status"] == "verified"
    path = store.backend._path(reference["storage_key"])
    other = ArtifactStore(store.metadata_store, FilesystemArtifactBackend(tmp_path / "other"))
    other.backend.put_bytes(path.read_bytes(), reference["storage_key"])
    assert other.verify(reference)["status"] == "unverified"
    path.write_bytes(b"corrupt")
    assert store.verify(reference)["status"] == "corrupt"
    path.unlink()
    assert store.verify(reference)["status"] == "missing"


def test_s3_digest_is_object_bytes_not_etag(store):
    backend = S3ArtifactBackend("fixture", prefix="prefix", endpoint_url="http://fixture", client=Mock())
    direct = ArtifactStore(store.metadata_store, backend)
    reference = publish(direct)
    payload = backend.client.put_object.call_args.kwargs["Body"]
    body = io.BytesIO(payload)
    backend.client.get_object.return_value = {"Body": body, "ETag": "not-a-sha256"}
    assert direct.verify(reference)["status"] == "verified"
    backend.client.get_object.assert_called_once_with(Bucket="fixture", Key=reference["storage_key"])
    assert body.closed
    other = ArtifactStore(store.metadata_store, S3ArtifactBackend("fixture", prefix="other", endpoint_url="http://fixture", client=Mock()))
    assert other.verify(reference)["status"] == "unverified"
    other.backend.client.get_object.assert_not_called()


def test_direct_mutable_source_rejected_before_publish(store, tmp_path, monkeypatch):
    import core.artifacts.store as module
    source = tmp_path / "input.txt"
    source.write_text("original")
    copy = module.atomic_copy
    def mutate_then_copy(src, dest):
        if src == source:
            source.write_text("changed")
        copy(src, dest)
    monkeypatch.setattr(module, "atomic_copy", mutate_then_copy)
    direct = ArtifactStore(store.metadata_store, store.backend)
    with pytest.raises(ValueError, match="changed during staging"):
        direct.store_file(source, artifact_type="input")
    assert store.backend.list_keys() == []
    assert store.metadata_store.find({}) == []


def cleanup_for(store):
    docs = Mock()
    docs.find.return_value = []
    vectors = Mock()
    vectors.list_ids.return_value = []
    graph = Mock()
    graph.list_record_ids.return_value = []
    return OrphanCleanupService("test", {}, docs, vectors, graph, store.metadata_store, store.backend,
                                artifact_spool=store.spool, canonical_artifact_ids=set)


def test_cleanup_protects_pending_refuses_incomplete_and_fences_deleted_receipt(store, monkeypatch):
    store.backend.down = True
    reference = publish(store)
    cleanup = cleanup_for(store)
    scan = cleanup.scan()
    assert scan["complete"]
    assert scan["pending_artifacts"][0]["artifact_id"] == reference["artifact_id"]
    assert scan["orphans"]["artifact_metadata_records"] == []
    assert not any(cleanup.delete()["deleted"].values())
    store.backend.down = False
    assert store.flush_pending() == []
    incomplete = store.spool.root / ".stage-incomplete"
    incomplete.mkdir()
    result = cleanup.delete()
    assert not result["complete"]
    assert not any(result["deleted"].values())
    incomplete.rmdir()
    result = cleanup.delete()
    assert result["deleted"]["artifact_metadata_records"] == 1
    assert result["deleted"]["artifact_storage_objects"] == 1
    assert cleanup.scan()["complete"]  # tombstone dirs aren't pending work
    monkeypatch.setattr(store.metadata_store, "get", Mock(side_effect=OSError("registry outage")))
    assert store.resolve(reference)["uri"] == ""
    assert store.spool.resolve(reference["artifact_id"], allow_receipt=True) is None


def test_cleanup_metadata_error_does_not_delete_blob(store, monkeypatch):
    reference = publish(store)
    cleanup = cleanup_for(store)
    monkeypatch.setattr(store.metadata_store, "delete", Mock(side_effect=OSError("registry outage")))
    result = cleanup.delete()
    assert result["deleted"]["artifact_storage_objects"] == 0
    assert store.verify(reference)["status"] == "verified"
    cleanup.document_store.find.side_effect = OSError("canonical scan outage")
    assert cleanup.delete()["complete"] is False


def test_accepted_results_and_checkpoints_protect_artifacts_without_memory(store, tmp_path, monkeypatch):
    from core.results import LocalExperimentStore
    import core.maintenance.orphans as module

    profile = {"name": "test", "storage": {"local_results_dir": str(tmp_path / "results")}}
    result_ref = publish(store)
    checkpoint_ref = publish(store)
    # Canonical local acceptance may succeed without memory or JSONL projection.
    local = LocalExperimentStore(profile, profile["storage"]["local_results_dir"])
    local.save_scoped({"checkpoint_origin_run_id": "origin", "checkpoint_run_id": "run",
                       "experiment_id": "trial", "artifact_records": [result_ref]})
    assert not (local.folder / "results.jsonl").exists()
    checkpoint_folder = tmp_path / "state" / "test"
    checkpoint_folder.mkdir(parents=True)
    (checkpoint_folder / "checkpoint.json").write_text(
        '{"stored_artifact_id": "' + checkpoint_ref["artifact_id"] + '"}')
    monkeypatch.setattr(module, "dev_path", lambda *parts: tmp_path.joinpath(*parts))
    cleanup = cleanup_for(store)
    cleanup.profile = profile
    cleanup.canonical_artifact_ids = None
    result = cleanup.delete()
    assert result["complete"], result["errors"]
    assert not result["orphans"]["artifact_metadata_records"]
    assert result["counts"]["referenced_artifacts"] == 2
    assert store.verify(result_ref)["status"] == "verified"
    assert store.verify(checkpoint_ref)["status"] == "verified"
    (checkpoint_folder / "checkpoint.json").write_text("{")
    assert not cleanup.delete()["complete"]


def test_cleanup_protects_scoped_mongo_results(store, monkeypatch, tmp_path):
    import core.maintenance.orphans as module
    reference = publish(store)
    import core.results as results
    client = mongomock.MongoClient()
    class SharedClient:
        def __enter__(self):
            return client
        def __exit__(self, *_):
            pass
    monkeypatch.setattr(results.pymongo, "MongoClient", lambda *_args, **_kwargs: SharedClient())
    monkeypatch.setattr(module, "dev_path", lambda *parts: tmp_path.joinpath(*parts))
    profile = {"name": "test"}
    results.ExperimentStore(profile).save_scoped({"checkpoint_origin_run_id": "origin", "checkpoint_run_id": "run",
        "experiment_id": "trial", "model": {"stored_artifact_id": reference["artifact_id"]}})
    cleanup = cleanup_for(store)
    cleanup.profile = profile
    cleanup.canonical_artifact_ids = None
    scan = cleanup.delete()
    assert scan["complete"]
    assert scan["counts"]["referenced_artifacts"] == 1
    assert store.verify(reference)["status"] == "verified"


@pytest.mark.parametrize("pages", [
    [{"Contents": [{"Key":"known"}], "IsTruncated":True}],
    [{"Contents": [], "IsTruncated":True, "NextContinuationToken":""}],
    [{"Contents": [], "IsTruncated":True, "NextContinuationToken":42}],
    [{"Contents": [], "IsTruncated":True, "NextContinuationToken":"same"},
     {"Contents": [], "IsTruncated":True, "NextContinuationToken":"same"}],
    [{"Contents": [], "IsTruncated":True, "NextContinuationToken":"a"},
     {"Contents": [], "IsTruncated":True, "NextContinuationToken":"b"},
     {"Contents": [], "IsTruncated":True, "NextContinuationToken":"a"}],
])
def test_incomplete_s3_listing_cannot_authorize_cleanup(store, pages):
    reference=publish(store)
    backend=S3ArtifactBackend("fixture",client=Mock())
    backend.client.list_objects_v2.side_effect=pages
    cleanup=cleanup_for(store)
    cleanup.artifact_backend=backend
    result=cleanup.delete()
    assert not result["complete"]
    assert not any(result["deleted"].values())
    assert any(error["backend"]=="artifact_storage" and "continuation token" in error["error"]
               for error in result["errors"])
    assert backend.client.list_objects_v2.call_count==len(pages)
    assert store.metadata_store.get(reference["artifact_id"])
    backend.client.delete_object.assert_not_called()


@pytest.mark.parametrize("response", [None, {}, {"IsTruncated":"false"}, {"IsTruncated":0},
    {"IsTruncated":False,"Contents":None}, {"IsTruncated":False,"Contents":{}},
    {"IsTruncated":False,"Contents":[{}]}, {"IsTruncated":False,"Contents":[{"Key":42}]},
    {"IsTruncated":False,"Contents":[{"Key":""}]}])
def test_malformed_s3_page_is_not_complete_empty_inventory(store,response):
    reference=publish(store)
    backend=S3ArtifactBackend("fixture",client=Mock())
    backend.client.list_objects_v2.return_value=response
    cleanup=cleanup_for(store)
    cleanup.artifact_backend=backend
    result=cleanup.delete()
    assert not result["complete"]
    assert not any(result["deleted"].values())
    assert store.metadata_store.get(reference["artifact_id"])
    backend.client.delete_object.assert_not_called()


def test_s3_empty_page_may_omit_contents():
    backend=S3ArtifactBackend("fixture",client=Mock())
    backend.client.list_objects_v2.return_value={"IsTruncated":False}
    assert backend.list_keys()==[]
