"""Offline HTTP-to-LangGraph Brainstorm acceptance test."""
from types import SimpleNamespace

from tests.test_explorer_routes import explorer
from tests.test_projection_roundtrip import stores, research_state


def test_iterate_select_execute_and_retry(explorer, monkeypatch, tmp_path):
    import json
    from core.graph import builder
    from web import service

    http, _ = explorer
    profile = service.load_profile("alpha")
    profile["pipeline"] = {"steps": ["implement"]}
    for module in ("core.application", "core.graph.builder"):
        monkeypatch.setattr(module + ".dev_path", lambda *parts: tmp_path.joinpath(*parts))
    cfg = service.load_brainstorm_config()
    cfg["stop_policy"].update(max_rounds_per_run=1, max_messages_per_run=3)
    monkeypatch.setattr(service, "load_brainstorm_config", lambda *_: cfg)
    monkeypatch.setattr("core.tools.research_tools.collect_memory", lambda *args: [
        dict(artifact_id="prior", title="Prior measurement", summary="Control scored 0.5", source="memory")])
    monkeypatch.setattr("core.brainstorm.engine.BrainstormEngine._score_brainstorm_research",
                        lambda self, state, role, artifacts, tools: [dict(a, relevance_score=9) for a in artifacts])
    plan = dict(proposals=[dict(name=n, hypothesis=n) for n in "ABC"],
                implementation_plans=[dict(proposal_name=n, class_name=n, plan="Measure mean") for n in "ABC"],
                success_criteria=["mean exceeds zero"])
    def model(step_name, **kwargs):
        content = json.dumps(plan if step_name == "brainstorm_plan" else {})
        return SimpleNamespace(invoke=lambda _: SimpleNamespace(content=content))
    monkeypatch.setattr("core.brainstorm.engine.get_llm", model)
    attempted = []
    def experiment(state, profile):
        name = state["proposals"][0]["name"]
        attempted.append(name)
        assert state["source_brainstorm_session_id"] == "acceptance"
        assert state["brainstorm_success_criteria"] == ["mean exceeds zero"]
        if name == "C":
            raise RuntimeError("test instrument offline")
        from core.graph.nodes.memory import persist_memory_records_for_state
        trial = dict(status="completed", experiment_id="acceptance-result", proposal_name=name,
                     proposal=state["proposals"][0], metrics={"mean": sum([1, 3])/2})
        persist_memory_records_for_state(profile, dict(state, experiment_results=[trial]))
        return {"experiment_results": [trial], "stored_result_ids": [trial["experiment_id"]]}
    monkeypatch.setitem(builder.STEP_REGISTRY, "implement", experiment)
    endpoint = "/api/brainstorm/sessions"
    response = http.post(endpoint, json=dict(profile_name="alpha", direction="Measure mean", session_id="acceptance"))
    assert response.status_code == 200, response.text
    url = endpoint + "/alpha/acceptance"
    def command(text):
        response = http.post(url + "/commands", json={"command": text})
        assert response.status_code == 200, response.text
        return response.json()["state"]
    for _ in range(4):
        command("continue")
    command("plan")
    state = command("feedback retain the baseline")
    assert state["progress"]["message_count"] == 15
    assert state["current_goal"] == "Measure mean"
    assert len(state["plan_draft"]["proposals"]) == 3
    assert state["consensus"]["evidence"][0]["artifact_id"] == "prior"
    assert http.post(url + "/execute", json={}).status_code == 400
    command("approve_plan A,C")
    changed = dict(state["plan_draft"], constraints=["use a held-out baseline"])
    assert not command({"type": "edit_plan", "plan": changed})["approved_plan"]
    assert http.post(url + "/execute", json={}).status_code == 400
    command("approve_plan A,C")
    for _ in range(2):
        assert http.post(url + "/execute", json={}).status_code == 200
    runs = http.get(url).json()["runs"]
    assert attempted == ["A", "C"]
    assert {r["candidate"]: r["status"] for r in runs} == {"A": "completed", "C": "failed"}
    assert next(r for r in runs if r["candidate"] == "A")["experiment_results"][0]["metrics"]["mean"] == 2
    failed = next(r for r in runs if r["candidate"] == "C")
    assert failed["result_record_ids"] == []
    assert "test instrument offline" in failed["errors"][0]
    record_id = next(r for r in runs if r["candidate"] == "A")["result_record_ids"][0]
    new = http.post(endpoint, json=dict(profile_name="alpha", source_experiment_record_id=record_id, autorun=False))
    assert new.status_code == 200, new.text
    assert new.json()["state"]["source_experiment_record_id"] == record_id
    assert new.json()["state"]["plan_draft"]["proposals"][0]["name"] == "A"
