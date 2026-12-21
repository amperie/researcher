from unittest.mock import Mock
import hashlib
import json

import pytest

from core.graph import director


@pytest.fixture
def profile():
    return {"director": {"parameters": {"scale": [0, 1]}, "stop_metric": "passed", "instructions": "test"}}


@pytest.fixture
def state(tmp_path):
    source = tmp_path / "candidate.py"
    source.write_text("class Candidate: pass")
    return dict(research_summary="paper", refined_ideas=[{"name": "idea"}],
                proposals=[{"name": "parent"}], errors=["old"], experiment_artifacts=[{}],
                trial_context=dict(id="one", sha256=hashlib.sha256(source.read_bytes()).hexdigest(), parameters={"scale": 1},
                                   implementation=dict(proposal_name="parent", class_name="Candidate",
                                                       script_path=str(source))),
                experiment_results=[{"metrics": {"passed": 0}}])


def choice(action, **changes):
    return dict(action=action, direction="test direction", reason="evidence", changes=changes)


@pytest.mark.parametrize("action,node", [
    ("research", "research"), ("ideate", "ideate"), ("redesign", "propose_experiments"),
    ("code", "implement"), ("tune", "prepare_experiment"), ("validate", "prepare_experiment"),
])
def test_routes(profile, state, action, node, monkeypatch):
    model = Mock()
    model.invoke.return_value.content = json.dumps(choice(action, **({"scale": .3} if action == "tune" else {})))
    monkeypatch.setattr(director, "get_llm", lambda *_: model)
    decision = director.decide(profile, state)
    start, seed = director.followup(state, decision)
    assert start == node
    assert ("research_summary" in seed) == (action != "research")
    assert not {"errors", "experiment_results", "experiment_artifacts", "trial_context"} & seed.keys()
    assert ("implementations" in seed) == (action in ("validate", "tune"))
    if action == "code":
        plan = seed["implementation_plans"][0]
        assert plan["class_name"] != "Candidate"
        assert plan["previous_source"] == "class Candidate: pass"
    if action == "tune":
        assert seed["trial_parameters"] == {"scale": .3}


@pytest.mark.parametrize("bad", [
    choice("unknown"), choice("tune"), choice("code", scale=.2), choice("tune", dataset=1),
    choice("tune", scale=True), choice("tune", scale=2), choice("tune", scale=1),
    choice("tune", scale=float("nan")), choice("tune", scale=.2, seed=7),
])
def test_invalid_routes_stop(profile, state, bad):
    assert director.validate_decision(profile, state, bad)["action"] == "stop"


def test_gate_and_no_evidence_stop(profile, state):
    state["experiment_results"][0]["metrics"]["passed"] = 1
    assert director.decide(profile, state)["action"] == "stop"
    assert director.decide(profile, {})["action"] == "stop"


def test_repeated_validation_stops(profile, state):
    state["director_history"] = director.followup(state, choice("validate"))[1]["director_history"]
    assert director.validate_decision(profile, state, choice("validate"))["action"] == "stop"


def test_no_round_trip_or_changed_candidate(profile, state):
    state["director_history"] = director.followup(state, choice("tune", scale=.25))[1]["director_history"]
    state["trial_context"]["parameters"] = {"scale": .25}
    assert director.validate_decision(profile, state, choice("tune", scale=1))["action"] == "stop"
    assert director.validate_decision(profile, state, choice("tune", scale=.5))["action"] == "tune"
    state["trial_context"]["sha256"] = "changed"
    assert director.validate_decision(profile, state, choice("validate"))["action"] == "stop"


def test_failed_trial_only_permits_repair_repeat_or_stop(profile, state):
    state["experiment_results"] = []
    state["trial_context"]["failure"] = "wrong shape"
    for action in ("code", "validate", "stop"):
        assert director.validate_decision(profile, state, choice(action))["action"] == action
    for action in ("ideate", "research", "redesign", "tune"):
        assert director.validate_decision(profile, state, choice(action))["action"] == "stop"


def test_bad_model_output_and_duplicate_direction_stop(profile, state, monkeypatch):
    state["research_direction"] = "Test Direction"
    assert director.validate_decision(profile, state, choice("research"))["action"] == "stop"
    model = Mock()
    model.invoke.return_value.content = "unparseable"
    monkeypatch.setattr(director, "get_llm", lambda *_: model)
    assert director.decide(profile, state)["action"] == "stop"


def test_director_respects_no_research():
    from core.graph.director import validate_decision
    result = validate_decision({"director": {"skip_research": True}}, {},
                               dict(action="research", reason="papers", direction="new question"))
    assert result["action"] == "stop" and "disabled" in result["reason"]


def test_ordered_failure_repairs_same_trial_then_replans(profile, state):
    profile["pipeline"] = {"steps": ["ideate", "implement", "prepare_experiment"]}
    trial = state["trial_context"]
    plan = [dict(name="first", parameters={"folds": 5}), dict(name="dependent")]
    trial.update(trials=plan, index=0, name="first", failure="Missing parameter acknowledgement")
    state["experiment_results"] = []
    decision = director.decide(profile, state)
    assert decision["action"] == "code"
    node, seed = director.followup(state, decision)
    assert node == "implement" and seed["trial_index"] == 0
    assert seed["implementation_plans"][0]["parameters"] == {"folds": 5}
    assert "experiment_results" not in seed
    state["director_history"] = seed["director_history"]
    node, fresh = director.followup(state, director.decide(profile, state))
    assert node == "ideate" and fresh["research_summary"] == "paper"
    assert not {"trial_index", "proposals", "implementations", "experiment_results"} & fresh.keys()


def test_ordered_failure_guards(profile, state):
    profile["pipeline"] = {"steps": ["implement"]}
    trial = state["trial_context"]
    trial.update(trials=[dict(name="first")], index=0, name="first")
    state["experiment_results"] = []
    assert director.decide(profile, state)["action"] == "stop"
    trial["failure"] = "bad parameters"
    state["experiment_results"] = [{"experiment_id": "other"}]
    assert director.decide(profile, state)["action"] == "stop"
    state["experiment_results"] = []
    trial["sha256"] = "changed"
    assert director.decide(profile, state)["action"] == "stop"
