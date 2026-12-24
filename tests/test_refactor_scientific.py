"""Regression cases for deterministic evaluation and honest execution status."""
import json
from unittest.mock import Mock

import pytest

from core.graph.nodes import evaluate
from core.graph.director import ordered_decision
from researcher.execution.queue import Queue, QueueReader


def result(name, value, **extra):
    return dict(proposal_name=name, metrics={} if value is None else {"score": value}, **extra)


@pytest.fixture
def evaluate_results(monkeypatch):
    monkeypatch.setattr(evaluate, "get_llm", lambda *_: Mock(invoke=Mock(return_value=Mock(content='{"best_proposal":"wrong"}'))))
    monkeypatch.setattr(evaluate, "get_prompt", lambda *_: "test")
    monkeypatch.setattr(evaluate, "persist_memory_records_for_state", Mock())
    def call(results, metric="score", **cfg):
        return evaluate.evaluate_node({"experiment_results": results}, {"evaluation": {"primary_metric": metric, **cfg}})["evaluation_summary"]
    return call


def test_loss_direction(evaluate_results):
    output = evaluate_results([dict(proposal_name="bad", metrics={"loss": .8}), dict(proposal_name="good", metrics={"loss": .1})], "loss")
    assert (output["best_proposal"], output["best_metric_value"]) == ("good", .1)
    assert output["metric_comparison"]["objective"] == "minimize"


def test_missing_negative_invalid_and_ties(evaluate_results):
    results = [result("missing", None), result("nonfinite", float("inf")), result("nan", float("nan")),
               result("boolean", True), result("malformed", "garbage"), result("good", -.1),
               result("tie", -.1), result("worse", -.5), result("failed", .9, evidence_status="failed")]
    output = evaluate_results(results)
    assert output["best_proposal"] == "good"
    assert output["metric_comparison"]["assumption"]
    assert output["metric_comparison"]["eligible_count"] == 3
    assert evaluate_results(results[:5])["best_metric_value"] is None


def test_explicit_direction_target_and_comparability(evaluate_results):
    results = [result("a", 1), result("b", 2), result("c", 4)]
    assert evaluate_results(results, metric_direction="minimize")["best_proposal"] == "a"
    definition = {"score": {"objective": "target", "unit": "points", "target": 2.2}}
    assert evaluate_results(results, metric_definitions=definition)["best_proposal"] == "b"
    mixed = [result("a", 1, evaluation_split="test"), result("b", 2, evaluation_split="train")]
    output = evaluate_results(mixed)
    assert output["best_proposal"] is None and output["metric_comparison"]["status"] == "incomparable"
    with pytest.raises(ValueError, match="unit"):
        evaluate_results(results, metric_definitions={"score": {"objective": "maximize"}})


def test_explicit_failed_ordered_trial_cannot_advance():
    state = {"trial_context": {"id": "trial", "index": 0, "trials": [{"name": "first", "gate": "ok"}, {"name": "second"}]},
             "experiment_results": [{"experiment_id": "trial", "evidence_status": "failed", "metrics": {"ok": 1}}]}
    assert ordered_decision(state)["action"] == "stop"


def test_failed_dependency_projection_and_retry(tmp_path):
    queue = Queue(tmp_path / "queue.db")
    def submit(name, after=None):
        return queue.submit(dict(request_id=name, after=after, priority=0, task="test", retries=0), ["run"])["id"]
    parent = submit("parent")
    child = submit("child", parent)
    grandchild = submit("grandchild", child)
    claim = queue.claim("worker", "host", lambda _: True)
    queue.finish(claim, False, "failed")
    reader = QueueReader(tmp_path / "queue.db")
    for job in (child, grandchild):
        record = reader.get(job)
        assert record["state"] == "queued" and record["dependency_status"] == "blocked"
        assert record["blocked_by"] == parent
    assert {j["id"] for j in reader.listing() if j.get("blocked_by") == parent} == {child, grandchild}
    eligible = Mock(return_value=True)
    assert queue.claim("worker", "host", eligible) is None
    eligible.assert_not_called()
    queue.change(parent, "resume")
    assert reader.get(child)["dependency_status"] == "waiting"
    queue.finish(queue.claim("worker", "host", lambda _: True), True, "ok")
    assert reader.get(child)["dependency_status"] == "ready"
    queue.finish(queue.claim("worker", "host", lambda _: True), True, "ok")
    assert queue.claim("worker", "host", lambda _: True)["id"] == grandchild


def test_early_graph_stop(tmp_path, monkeypatch):
    import main
    from core.graph import builder
    monkeypatch.setattr(builder, "dev_path", lambda *p: tmp_path.joinpath(*p))
    monkeypatch.setattr(main, "dev_path", lambda *p: tmp_path.joinpath(*p))
    monkeypatch.setitem(builder.STEP_REGISTRY, "plan_implementation", lambda *_: {"planning_error": "not feasible"})
    later = Mock(return_value={})
    monkeypatch.setitem(builder.STEP_REGISTRY, "implement", later)
    profile = {"name": "sample", "pipeline": {"steps": ["plan_implementation", "implement"]}}
    final = main.run_pipeline_graph("sample", profile, initial_state={}, start_node="plan_implementation", print_results=False)
    assert final["pipeline_outcome"]["status"] == "stopped"
    assert final["pipeline_outcome"]["last_stage"] == "plan_implementation"
    assert not (tmp_path / "state/sample/after_implement.json").exists()
    assert json.loads((tmp_path / "state/sample/after_plan_implementation.json").read_text())["pipeline_outcome"]["status"] == "stopped"
    later.assert_not_called()


def test_empty_evidence_and_historical_projection(evaluate_results):
    from web.progress import stage_outcome
    from core.graph.history import safe
    assert evaluate_results([])["metric_comparison"]["status"] == "no_valid_results"
    assert safe({"metrics": {"bad": float("inf"), "good": 2}}) == {"metrics": {"bad": None, "good": 2}}
    state = {"pipeline_outcome": {"last_stage": "evaluate", "status": "partial", "reason": "no evidence"}}
    assert stage_outcome({"state": state, "stage": "evaluate", "writes": []}) == ("partial", "no evidence")
    assert stage_outcome({"state": {}, "stage": "evaluate", "writes": []})[0] == "succeeded"


@pytest.mark.parametrize("extra", [dict(status="partial"), dict(metrics="malformed")])
def test_invalid_result_shape(evaluate_results, extra):
    row = result("bad", 12)
    row.update(extra)
    assert evaluate_results([row, result("good", 1)])["best_proposal"] == "good"


@pytest.mark.parametrize("extra", [dict(seed=2), dict(metric_unit="seconds"), dict(evaluation_protocol="other"),
    dict(provenance=["bad"]), dict(evaluation_protocol="conflict", provenance={"config":{"protocol":"first"}})])
def test_incompatible_metadata(evaluate_results, extra):
    base = result("a", 1, seed=1, metric_unit="points", evaluation_protocol="first")
    other = result("b", 2, seed=1, metric_unit="points", evaluation_protocol="first")
    other.update(extra)
    assert evaluate_results([base, other])["metric_comparison"]["status"] == "incomparable"


def test_aggregate_and_canonical_kg(evaluate_results):
    from core.memory import research_kg as kg
    results = [result("a", 1, seed=1, aggregation_group="folds"), result("b", 2, seed=2, aggregation_group="folds")]
    assert evaluate_results(results)["best_proposal"] == "b"
    profile = {"evaluation": {"primary_metric":"loss", "thresholds": {"loss": .2}}}
    assert kg._supports_hypothesis({}, {"loss": .1}, profile)
    assert not kg._supports_hypothesis({}, {"loss": .8}, profile)
    assert kg._metric_bands_from_profile(profile)[0]["operator"] == "<="
    assert not kg._supports_hypothesis({}, {"loss": True}, profile)


def test_unknown_and_declared_metric_validation(evaluate_results):
    for definition, match in [("bad", "object"), ({"unit": "x", "objective":"other"}, "objective"),
                              ({"unit":"x", "objective":"target", "target":float("nan")}, "objective")]:
        with pytest.raises(ValueError, match=match):
            evaluate_results([result("a", 1)], metric_definitions={"score": definition})
    with pytest.raises(ValueError, match="metric_direction"):
        evaluate_results([result("a", 1)], metric_direction="bad")
    with pytest.raises(ValueError, match="object"):
        evaluate_results([result("a", 1)], metric_definitions=["bad"])
    assert evaluate_results([result("a", 1)], "auc")["metric_comparison"]["objective"] == "maximize"
    assert evaluate_results([result("a", "0.25")])["best_metric_value"] == .25
    assert evaluate_results([result("a", "0.25")], metric_definitions={"score":{"unit":"1","objective":"maximize"}})["best_proposal"] is None


def test_cancelled_parent(tmp_path):
    queue = Queue(tmp_path / "jobs.db")
    parent = queue.submit(dict(request_id="p", priority=0, task="test", retries=0), ["run"])["id"]
    child = queue.submit(dict(request_id="c", after=parent, priority=0, task="test", retries=0), ["run"])["id"]
    queue.change(parent, "cancel")
    assert "cancelled" in queue.get(child)["blocked_reason"]
    from web.progress import execution
    assert execution(queue.get(child), queue.events(child), local=False)["loops"][0]["steps"][0]["status"] == "blocked"
    queue.change(parent, "resume")
    assert queue.get(child)["dependency_status"] == "waiting"


@pytest.mark.parametrize("stage,state", [("validate", {}), ("check_experiment_jobs", {"experiment_jobs":[{"status":"failed"}]}),
    ("check_experiment_jobs", {}), ("execute_experiment", {"experiment_results":[{"status":"partial"}]}),
    ("evaluate", {}), ("store_results", {}), ("implement", {}), ("prepare_experiment", {}), ("create_dataset", {})])
def test_incomplete_stage_outcomes(stage, state):
    from core.graph.builder import _stage_outcome
    assert _stage_outcome({"pipeline":{"steps":[stage]}}, stage, state, {})["status"] == "partial"


def test_result_omission_not_credible():
    from core.graph.metrics import compare
    from core.memory import research_kg as kg
    assert compare([None, {}, {"metrics":{"score":3}, "missing_evidence":["test"]}], "score", {})[0] is None
    profile = {"evaluation":{"primary_metric":"score"}}
    assert kg._primary_metric_value(profile, {}, {}) is None
    assert kg._hypothesis_status({}, {}, profile) == "unverified"
    assert kg._metric_bands_for_value("score", float("inf"), {}) == []
    assert kg._evidence_confidence({}, {}, profile) == "unknown"


def test_llm_unavailable_does_not_override_ranking(monkeypatch, evaluate_results):
    monkeypatch.setattr(evaluate, "get_llm", Mock(side_effect=RuntimeError("offline")))
    out = evaluate_results([result("good", .4)])
    assert out["best_proposal"] == "good" and out["llm_analysis_status"] == "unavailable"


def test_no_comparable_director_evidence(monkeypatch):
    from core.graph import director
    llm = Mock()
    monkeypatch.setattr(director, "get_llm", llm)
    state = {"experiment_results":[result("a", float("nan"))], "evaluation_summary":{"metric_comparison":{"status":"no_valid_results"}}}
    assert director.decide({"director":{}}, state)["action"] == "stop"
    llm.assert_not_called()


def test_partial_execution_remains_visible_as_trial():
    from web.progress import campaign_trials
    base={"state":{"trial_context":{"id":"trial","name":"Control"}},"date":"2026-01-01"}
    trials=campaign_trials("run",[{"steps":[{**base,"stage":"prepare_experiment","status":"succeeded"},
                                               {**base,"stage":"execute_experiment","status":"partial"}]}],"demo")
    assert len(trials)==1 and trials[0]["status"]=="partial"


def test_hypothesis_without_threshold_is_not_contradicted():
    from core.memory import research_kg as kg
    profile={"evaluation":{"primary_metric":"loss"}}
    assert kg._hypothesis_status({},{"loss":0.25},profile)=="unverified"
    assert kg._hypothesis_status({"hypothesis_supported":False},{"loss":0.25},profile)=="contradicted"
    profile["evaluation"]["thresholds"]={"loss":0.1}
    profile["knowledge_graph"]={"metrics":{"loss":{"direction":"target"}}}
    assert kg._hypothesis_status({},{"loss":0.25},profile)=="unverified"
