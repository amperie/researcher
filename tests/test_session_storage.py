import sys
from types import SimpleNamespace
from unittest.mock import Mock

import mongomock
import pytest

from core.artifacts import store
from core.brainstorm import engine
from core.maintenance import dev_cleanup as cleanup
from core.memory import backends
from core.memory.service import MemoryService
from tests.test_projection_roundtrip import stores


def test_session_round_trip_and_handoff(stores, monkeypatch):
    docs, _ = stores
    profile = {"name": "alpha"}
    memory = MemoryService(
        profile=profile, document_store=docs, vector_store=Mock(), graph_store=backends.NoopMemoryGraphStore()
    )
    monkeypatch.setattr(MemoryService, "for_profile", lambda p: memory)
    with pytest.raises(KeyError):
        engine.load_brainstorm_session(profile, "missing")
    state = engine.create_brainstorm_state(profile_name="alpha", direction="question", brainstorm_cfg={})
    state["plan_draft"]["proposals"] = [{"name": "trial"}]
    controller = engine.BrainstormEngine(profile, {})
    output = []
    for action in ("summary", "edit_plan", "approve_plan", "start_execution"):
        controller.apply_command(state, {"type": action}, emit=output.append)
    assert state["approved_plan"] and state["status"] == "approved_for_execution"
    assert any("terminal" in line for line in output)
    engine.persist_brainstorm_session(profile, {}, state)
    restored = engine.load_brainstorm_session(profile, state["session_id"])
    assert restored["approved_plan"]
    assert memory.find_one_record({"object_type": "brainstorm_plan"})["metadata"]["approved"]
    build, run = Mock(), Mock(return_value={"experiment_results": [{"status": "completed"}]})
    node, result = engine.execute_brainstorm_handoff(
        restored,
        {},
        build_initial_state_fn=build,
        run_pipeline_graph_fn=run,
        profile_name="alpha",
        profile=profile,
    )
    assert build.call_args.args[1] == "question"
    assert run.call_args.kwargs["start_node"] == node and result["runs"][0]["status"] == "completed"


def test_research_request_is_one_shot(monkeypatch):
    controller = engine.BrainstormEngine({}, {})
    monkeypatch.setattr(controller, "run_until_pause", Mock())
    state = dict(
        current_goal="goal", role_configs=[dict(persona_type="researcher", tools=["memory"])],
        progress=dict(round_index=3),
        consensus=dict(open_questions=["question"], next_recommendation="next"),
    )
    controller.apply_command(state, dict(type="request_research", query="specific"))
    assert state["progress"]["round_index"] == 3
    assert controller._research_query_for_round(state) == "specific"
    assert "question" in controller._research_query_for_round(state)
    state["consensus"].pop("open_questions")
    assert controller._research_query_for_round(state) == "goal next"
    plans, errors = engine._normalize_brainstorm_proposals([{}, "{}", "plain", None])
    assert [p["name"] for p in plans] == ["proposal_1", "proposal_2", "proposal_3"]
    assert len(errors) == 2
    assert engine._compact_value({"raw": 2, "nested": ["  a "]}, max_text_chars=3) == {"nested": ["a"]}


def test_storage_selection(tmp_path, monkeypatch):
    cfg = SimpleNamespace(mongo_url="mongodb://localhost", artifact_store_root=str(tmp_path))
    for module in (backends, store):
        monkeypatch.setattr(module, "get_config", lambda: cfg)
    monkeypatch.setattr("pymongo.MongoClient", mongomock.MongoClient)
    profile = dict(name="alpha", storage=dict(mongodb_results_db="results"))
    docs = backends.get_memory_document_store(profile)
    assert docs.db_name == "results" and docs.domain == "alpha"
    assert isinstance(backends.get_memory_graph_store(profile), backends.NoopMemoryGraphStore)
    profile["storage"]["memory_graph_backend"] = "neo4j"
    with pytest.raises(ValueError):
        backends.get_memory_graph_store(profile)
    profile["storage"].update(memory_neo4j_uri="bolt://localhost", memory_neo4j_username="user")
    monkeypatch.setitem(sys.modules, "neo4j", Mock())
    assert isinstance(backends.get_memory_graph_store(profile), backends.Neo4jMemoryGraphStore)
    local = store.get_artifact_store(profile)
    assert local.backend.list_keys() == []
    assert local.store_json({"count": 1}, artifact_type="run")["artifact_id"]
    cfg.artifact_store_backend = "s3"
    with pytest.raises(ValueError, match="s3_bucket"):
        store.get_artifact_store()
    cfg.s3_bucket = "runs"
    cfg.s3_endpoint_url = "https://objects.invalid"
    monkeypatch.setitem(sys.modules, "boto3", Mock())
    remote = store.get_artifact_store()
    assert remote.store_json({}, artifact_type="run")["uri"].startswith(cfg.s3_endpoint_url)


def test_cleanup_cannot_remove_root_or_siblings(tmp_path):
    root = tmp_path / "dev"
    root.mkdir()
    sibling = tmp_path / "dev2"
    sibling.mkdir()
    file = sibling / "keep"
    file.touch()
    report = cleanup.CleanupSummary()
    for fn, path in [
        (cleanup._delete_dir, root),
        (cleanup._delete_file, file),
        (cleanup._delete_dir, sibling),
        (cleanup._delete_empty_dir, sibling),
    ]:
        fn(path, dev_root=root, summary=report)
    assert root.exists() and file.exists() and len(report.errors) == 4
    assert cleanup._parse_dt("bad") is None
    assert cleanup._parse_dt("2026-01-01").tzinfo
