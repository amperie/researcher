"""Storage contracts and framework dependency direction."""
import ast
import sqlite3
from pathlib import Path
from unittest.mock import Mock

import mongomock
import pytest

from core.results import ExperimentStore, TrackingStore
from researcher.execution.queue import Queue, QueueReader
from researcher.journal import CampaignJournal
from researcher.storage import FileStore


def test_storage_boundary():
    root = Path(__file__).resolve().parents[1]
    drivers = {"pymongo", "mlflow", "chromadb", "neo4j", "boto3", "sqlite3", "psycopg"}
    adapters = {
        "core/results.py", "core/memory/backends.py", "core/tools/chroma_tool.py",
        "core/artifacts/store.py", "core/llm/usage.py", "core/platform/database.py",
        "researcher/execution/queue.py", "researcher/journal.py", "researcher/publication_store.py",
    }
    paths = [root / "main.py", root / "run_node.py"]
    for folder in ("core", "researcher", "web", "navigator", "configs"):
        paths.extend((root / folder).rglob("*.py"))
    violations = []
    for path in paths:
        name = path.relative_to(root).as_posix()
        if name in adapters or path.name.startswith("test_"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf8"))):
            imports = [n.name for n in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom):
                imports.append(node.module or "")
            if any(i.split(".")[0] in drivers for i in imports):
                violations.append((name, node.lineno, "driver"))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in {"read_text", "write_text", "read_bytes", "write_bytes", "open", "glob", "rglob"}:
                    if not name.startswith(("core/artifacts/", "core/maintenance/", "researcher/execution/guard.py", "researcher/storage.py")):
                        violations.append((name, node.lineno, node.func.attr))
    assert not violations


def test_colliding_experiment_ids(monkeypatch):
    client = mongomock.MongoClient()
    monkeypatch.setattr("core.results.pymongo.MongoClient", lambda *a, **kw: client)
    a, b = [ExperimentStore({"name": name}) for name in ("first", "second")]
    doc = dict(experiment_id="shared", proposal_name="plan", root_run_family_id="family")
    other = b.save(doc, replace=False)
    key = a.save(doc, replace=True)
    assert other != key == a.save(dict(doc, value=1), replace=True)
    assert a.get("plan")["value"] == 1
    assert b.get("shared") == dict(doc, profile="second")
    assert a.family("family") == a.recent(1) == [a.get("shared")]
    assert ExperimentStore({"name": "third"}).get("shared") is None


def test_rollback_and_read_only(tmp_path):
    path = tmp_path / "queue.db"
    Queue(path)
    reader = QueueReader(path)
    assert reader.listing() == []
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        with reader.transaction() as db:
            db.execute("DELETE FROM workers")
    journal = CampaignJournal(tmp_path / "test.db")
    with pytest.raises(RuntimeError):
        with journal.writer() as writer:
            assert writer.resume("k", {}) == (0, {})
            raise RuntimeError("provider failed")
    with journal.writer() as writer:
        assert writer.resume("k", {}) == (0, {})
        writer.append(1, "k", "{}")
    assert list(journal.steps()) == [(1, {})]


def test_snapshot_failure_preserves_previous(tmp_path):
    dest = tmp_path / "state.json"
    FileStore.snapshot(dest, {"v": 1})
    cycle = []
    cycle.append(cycle)
    with pytest.raises(ValueError):
        FileStore.snapshot(dest, cycle)
    assert FileStore.load(dest) == {"v": 1}
    assert list(tmp_path.iterdir()) == [dest]


def test_tracking_uses_isolated_client(monkeypatch):
    factory = Mock()
    monkeypatch.setattr("mlflow.tracking.MlflowClient", factory)
    client = factory.return_value
    client.create_run.return_value.info.run_id = "run"
    args = ("uri", "experiment", "plan", "id", "direction", {"ok": True, "acc": 0}, {"metrics": None}, "profile")
    assert TrackingStore.publish(*args) == "run"
    factory.assert_called_once_with(tracking_uri="uri")
    assert [m.key for m in client.log_batch.call_args.kwargs["metrics"]] == ["acc"]
    client.set_terminated.assert_called_once_with("run")
    client.log_batch.side_effect = RuntimeError("failure")
    with pytest.raises(RuntimeError):
        TrackingStore.publish(*args)
    client.set_terminated.assert_called_with("run", status="FAILED")


def test_shared_memory_domains():
    from core.memory.backends import MongoMemoryDocumentStore

    client = mongomock.MongoClient()
    a, b = [MongoMemoryDocumentStore("", "shared", client=client, domain=d) for d in ("a", "b")]
    for store in (a, b):
        store.upsert(dict(record_id="same", domain=store.domain))
    assert a.get("same")["domain"] == "a"
    assert b.find({}) == [b.get("same")]
    assert not a.find({"domain": "b"})
    with pytest.raises(ValueError):
        b.upsert(dict(record_id="same", domain="a"))


def test_explorer_queue_without_adapter(tmp_path, monkeypatch):
    from web import progress

    monkeypatch.setenv("RESEARCHER_EXECUTION_HOME", str(tmp_path))
    (tmp_path / "config.json").write_text("{}")
    job = Queue(tmp_path / "queue.db").submit(
        dict(priority=0, task="test", request_id="abc"), ["test"])
    detail = progress.detail("job-" + job["id"])
    assert detail["loops"][0]["steps"][0]["status"] == "queued"
    assert not hasattr(progress.execution_queue(), "submit")
