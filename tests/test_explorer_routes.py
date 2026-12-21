from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from web import service
from web.app import app
from tests.test_projection_roundtrip import stores, research_state
from core.memory.service import MemoryService
from core.memory.defaults import build_core_memory_records
from core.memory.backends import NoopMemoryGraphStore
from core.results import ExperimentStore


@pytest.fixture
def explorer(stores, research_state, monkeypatch):
    docs, artifacts = stores
    profile = dict(name="alpha", evaluation={"primary_metric": "accuracy"})
    records = build_core_memory_records(profile, research_state)
    for record in records:
        docs.upsert(record)
    memory = MemoryService(
        profile=profile, document_store=docs, vector_store=Mock(), graph_store=NoopMemoryGraphStore()
    )
    monkeypatch.delenv("RESEARCHER_UNASSIGNED_SOURCE", raising=False)
    monkeypatch.setattr(service, "load_profile", lambda name: profile)
    monkeypatch.setattr(service, "list_profiles", lambda: ["alpha"])
    monkeypatch.setattr(service, "get_memory_document_store", lambda _: docs)
    monkeypatch.setattr(service, "get_memory_graph_store", lambda _: NoopMemoryGraphStore())
    monkeypatch.setattr(MemoryService, "for_profile", lambda _: memory)
    monkeypatch.setattr(ExperimentStore, "_results", lambda *_: docs.client.db.results)
    monkeypatch.setattr("core.results.pymongo.MongoClient", lambda *_a, **_k: docs.client)
    monkeypatch.setattr(
        "core.artifacts.store.MongoArtifactMetadataStore", lambda **kw: artifacts.metadata_store
    )
    key = next(r["record_id"] for r in records if r["object_type"] == "experiment_result")
    with TestClient(app) as http:
        yield http, "/api/runs/alpha/" + key


def test_inspect_and_reuse(explorer):
    http, path = explorer
    assert http.get("/api/runs").json()["runs"]
    assert http.get("/api/diagnostics").json()["profiles"][0]["loaded"]
    assert http.get("/api/runs/alpha/missing").status_code == 404
    response = http.get(path)
    assert response.status_code == 200, response.text
    detail = response.json()["run"]
    assert detail["text_panels"] and detail["record"]["domain"] == "alpha"
    for endpoint, payload in [
        ("handoffs", dict(launch_direction="repeat")),
        ("proposal-seeds", dict(proposal_template={"name": "study"}, research_direction="new")),
    ]:
        assert http.post(path + "/" + endpoint, json={}).status_code == 400
        saved = http.post(path + "/" + endpoint, json=payload)
        assert saved.status_code == 200, saved.text
        assert "repeat" in http.get(path).text


def test_sessions(explorer, monkeypatch):
    http, _ = explorer
    state = dict(status="paused", session_id="s")
    engine = Mock()
    engine.run_until_pause.return_value = state
    engine.apply_command.return_value = {**state, "status": "approved_for_execution"}
    for name, value in dict(
        BrainstormEngine=engine,
        load_brainstorm_config={},
        resolve_brainstorm_seed={},
        create_brainstorm_state=state,
        load_brainstorm_session=state,
        persist_brainstorm_session=None,
        execute_brainstorm_handoff=("research", {}),
    ).items():
        monkeypatch.setattr(service, name, Mock(return_value=value))
    endpoint = "/api/brainstorm/sessions"
    assert http.post(endpoint, json={}).status_code == 400
    assert (
        http.post(endpoint, json={"profile_name": "alpha", "direction": "demo"}).json()["session_id"] == "s"
    )
    endpoint += "/alpha/s"
    assert http.get(endpoint).json()["status"] == "paused"
    assert (
        http.post(endpoint + "/commands", json={"command": "execute"}).json()["status"]
        == "approved_for_execution"
    )
    state["status"] = "approved_for_execution"
    response = http.post(endpoint + "/execute", json={})
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("exception,code", [(KeyError, 404), (ValueError, 400), (RuntimeError, 500)])
def test_session_errors(explorer, monkeypatch, exception, code):
    http, _ = explorer
    monkeypatch.setattr(service, "load_brainstorm_session", Mock(side_effect=exception("invalid")))
    url = "/api/brainstorm/sessions/alpha/session"
    for method, path in [("GET", url), ("POST", url + "/commands"), ("POST", url + "/execute")]:
        assert http.request(method, path).status_code == code


def test_cleanup_confirmation(explorer, monkeypatch):
    http, _ = explorer
    delete = Mock(return_value={"deleted": {}})
    monkeypatch.setattr(service, "delete_profile_orphans", delete)
    monkeypatch.setattr(service, "scan_profiles", Mock(return_value={"totals": {}}))
    assert http.post("/api/admin/orphans/scan").status_code == 200
    for flag in [None, False, "false", 1]:
        assert http.post("/api/admin/orphans/delete", json={"confirm": flag}).status_code == 400
    delete.assert_not_called()
    assert http.post("/api/admin/orphans/delete", json={"confirm": True}).status_code == 200
    delete.assert_called_once()
