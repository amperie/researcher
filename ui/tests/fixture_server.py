"""Serve the real Researcher app against disposable, deterministic synthetic data.

No external credentials, services, costly models, real writes, or research jobs.
Mongo uses mongomock; vector/graph/tracking adapters are explicitly synthetic;
queue, journal, history, provider wire and filesystem artifacts use real code.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[2]
PORT = int(os.environ.get("UI_TEST_PORT", "18194"))
sys.path.insert(0, str(ROOT))


def setup(root: Path):
    # Set isolation before importing application modules.
    home, dev, journals, queue_dir, profiles = [root / name for name in ("home", "dev", "journals", "queue", "profiles")]
    for path in (home, dev, journals, queue_dir, profiles):
        path.mkdir(parents=True)
    config = home / ".config/researcher"
    config.mkdir(parents=True)
    (config / "storage.json").write_text(json.dumps({str(ROOT / "dev"): str(dev)}))
    os.environ.update(HOME=str(home), DEV_ROOT=str(dev), RESEARCHER_JOURNALS=str(journals),
                      RESEARCHER_EXECUTION_HOME=str(queue_dir), RESEARCHER_PROFILES=str(profiles),
                      MONGO_URL="mongodb://127.0.0.1:1/?serverSelectionTimeoutMS=100", CHROMA_HOST="127.0.0.1", CHROMA_PORT="1")
    os.environ.pop("RESEARCHER_UNASSIGNED_SOURCE", None)
    manifests = []
    for mode in ("legacy", "catalog", "partial", "bad-root", "missing", "many", "empty"):
        path = root / (mode + ".json")
        methods = ["explorer.runs", "explorer.detail", "explorer.artifact"]
        spec = {"api": "researcher/1", "command": ["{python}", str(ROOT / "ui/tests/fixtures/explorer.py"), mode], "methods": methods, "timeout": 10}
        if mode in ("catalog", "partial", "bad-root"):
            methods.append("explorer.presentation")
            spec["presentation_versions"] = ["researcher.presentation/1"]
        path.write_text(json.dumps(spec))
        manifests.append(str(path))
    os.environ["RESEARCHER_PRIMARY_EXPLORER"] = str(ROOT / "examples/extensions/semantic/provider.json")
    os.environ["RESEARCHER_EXPLORERS"] = os.pathsep.join([*manifests, str(ROOT / "examples/extensions/semantic-cleanroom/provider.json"), str(root / "unavailable-provider.json")])

    from researcher import run
    run(ROOT / "examples/mae.json", journals / "example.db")
    from core.graph.history import record
    for i, stage in enumerate(("research", "evaluate", "director")):
        state = {"profile_name": "calibration-fixture", "root_run_family_id": "calibration-family", "research_direction": "Can calibration reduce held-out error?", "loop_index": 1,
                 "checkpoint_run_id": "history-fixture", "research_summary": "Synthetic recorded research question.", "revision": i + 1}
        if stage == "director":
            state["director_decision"] = {"action": "continue", "reason": "Repeat on independent data", "direction": "New held-out split"}
        record(dev / "state" / "calibration-fixture", stage, state, state)
    # Use actual local queue storage and read projection; no worker starts.
    from researcher.execution.queue import Queue
    (queue_dir / "config.json").write_text("{}")
    queue = Queue(queue_dir / "queue.db")
    parent = queue.submit({"request_id": "fixture-parent", "task": "Offline prerequisite", "priority": 10, "mode": "full"}, ["prepare", "publish"])
    queue.change(parent["id"], "cancel")
    queue.submit({"request_id": "fixture-child", "task": "Offline dependent assessment", "priority": 5, "mode": "full", "after": parent["id"]}, ["prepare", "publish"])

    # Lifecycle snapshots through the actual queue state transitions; no worker process
    # or experiment command is ever launched.
    def queued(name, title):
        return queue.submit({"request_id": name, "task": title, "priority": 5, "mode": "full", "retries": 0}, ["prepare", "publish"])
    queued("fixture-queued", "Synthetic queued assessment")
    running = queued("fixture-running", "Synthetic running assessment")
    queue.claim("fixture-running-worker", "fixture-machine", lambda job: job["id"] == running["id"])
    failed = queued("fixture-failed", "Synthetic failed assessment")
    claim = queue.claim("fixture-failed-worker", "fixture-machine", lambda job: job["id"] == failed["id"])
    queue.finish(claim, False, "Synthetic evaluation refused incomplete input")
    succeeded = queued("fixture-succeeded", "Synthetic completed assessment")
    claim = queue.claim("fixture-completed-worker", "fixture-machine", lambda job: job["id"] == succeeded["id"])
    queue.finish(claim, True, "Synthetic preparation recorded", result={"metrics": {"count": 0}})
    claim = queue.claim("fixture-completed-worker", "fixture-machine", lambda job: job["id"] == succeeded["id"])
    queue.finish(claim, True, "Synthetic publication recorded", result={"metrics": {"count": 0}})
    queue.heartbeat("fixture-running-worker", {"stage": "prepare", "host": "fixture-machine"})

    # Deterministic archive fixture plus explicit non-LLM Ask implementation.
    from navigator import routes
    real_install = routes.install
    archive = {"fixture-archive": {"id": "fixture-archive", "title": "Archived calibration review", "profile": "calibration-fixture", "loops": [{"title": "Saved evidence", "steps": [
        {"title": "Reference evidence", "stage": "evaluate", "date": "2026-01-03T12:00:00+00:00", "source": "Archive", "status": "recorded", "summary": "One synthetic review; uncertainty remains.", "groups": {"Evidence": [{"label": "Measured value", "text": "0.42 mm"}]}, "state": {"measured": 0.42}}
    ]}]}}
    routes.install = lambda app, **kwargs: real_install(app, loader=lambda: (archive, []), answer=lambda *_: "The recorded synthetic review measured 0.42 mm; see step 1.")

    # The saved-record/maintenance adapters follow the existing API test fixture.
    import mongomock
    from core.memory.backends import MongoMemoryDocumentStore, NoopMemoryGraphStore
    from core.artifacts.store import ArtifactStore, FilesystemArtifactBackend, MongoArtifactMetadataStore
    from core.artifacts.spool import ArtifactSpool
    from core.memory.service import MemoryService
    from core.memory.defaults import build_core_memory_records
    from core.results import ExperimentStore, TrackingStore
    from tests.test_projection_roundtrip import research_state
    from web import service
    import core.maintenance.orphans as cleanup
    from web.app import app
    profile = {"name": "alpha", "evaluation": {"primary_metric": "accuracy"}, "storage": {"local_results_dir": str(root / "results")}}
    (root / "results").mkdir()
    client = mongomock.MongoClient()
    docs = MongoMemoryDocumentStore("", "db", client=client, domain="alpha")
    meta = MongoArtifactMetadataStore("", "db", client=client)
    spool = ArtifactSpool(root / "spool")
    artifacts = ArtifactStore(meta, FilesystemArtifactBackend(root / "files"), spool=spool)
    state = research_state.__wrapped__()
    records = build_core_memory_records(profile, state)
    for rec in records:
        docs.upsert(rec)
    linked = next(rec for rec in records if rec["object_type"] == "experiment_result")
    archive["fixture-linked-record"] = {
        **archive["fixture-archive"], "id": "fixture-linked-record",
        "title": "Archived review linked to saved experiment", "profile": "alpha",
        "record_ids": [linked["record_id"], "unavailable-record", "invalid/record"],
    }
    kept = artifacts.store_json({"observation": "kept"}, artifact_type="result", profile_name="alpha")
    artifacts.store_json({"observation": "orphan"}, artifact_type="result", profile_name="alpha")
    docs.upsert({"domain": "alpha", "record_id": "live-reference", "blob_refs": [kept]})
    vector = Mock()
    vector.get_by_id.return_value = None
    vector.list_ids.return_value = ["live-reference"]
    graph = NoopMemoryGraphStore()
    memory = MemoryService(profile=profile, document_store=docs, vector_store=vector, graph_store=graph)
    service.load_profile = lambda name: profile if name == "alpha" else None
    service.list_profiles = lambda: ["alpha"]
    service.get_memory_document_store = lambda _: docs
    service.get_memory_graph_store = lambda _: graph
    service.get_memory_vector_store = lambda _: vector
    MemoryService.for_profile = lambda _: memory
    ExperimentStore._results = lambda *_: docs.client.db.results
    import core.results
    core.results.pymongo.MongoClient = lambda *_a, **_k: docs.client
    import core.artifacts.store
    core.artifacts.store.MongoArtifactMetadataStore = lambda **kw: meta
    TrackingStore.bundle = staticmethod(lambda *_: {"ui_url": "", "available": False})
    cleanup.get_memory_document_store = lambda _: docs
    cleanup.get_memory_vector_store = lambda _: vector
    cleanup.get_memory_graph_store = lambda _: graph
    cleanup.get_artifact_store = lambda _: artifacts
    service._load_profiles = lambda profile_name=None: {"alpha": profile} if profile_name in (None, "alpha") else {}
    return app


if __name__ == "__main__":
    import uvicorn
    with tempfile.TemporaryDirectory(prefix="researcher-ui-fixture-") as tmp:
        app = setup(Path(tmp))
        uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
