import hashlib
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core.graph import director as d
from core.graph.nodes import validate


@pytest.fixture
def trial(tmp_path):
    path = tmp_path / "model.py"
    path.write_text("class Run: pass")
    impl = dict(proposal_name="one", script_path=str(path))
    ctx = dict(
        id="a",
        index=0,
        implementation=impl,
        parameters={"scale": 1},
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
    )
    return dict(
        trial_context=ctx,
        experiment_results=[dict(experiment_id="a", metrics={"score": 0})],
        proposals=[dict(name="one")],
        research_summary="papers",
        refined_ideas=[{"name": "idea"}],
    )


@pytest.mark.parametrize("action", ["research", "ideate", "redesign", "code", "tune", "validate", "stop"])
def test_route_and_isolation(trial, action, monkeypatch):
    policy = dict(director=dict(instructions="choose", parameters={"scale": [0, 5]}))
    choice = dict(action=action, direction="try another", reason="evidence")
    if action == "tune":
        choice["changes"] = {"scale": 2}
    llm = Mock()
    llm.invoke.return_value.content = json.dumps(choice)
    monkeypatch.setattr(d, "get_llm", lambda *_: llm)
    decision = d.decide(policy, trial)
    assert decision["action"] == action
    if action == "stop":
        return
    node, seed = d.followup(trial, decision)
    assert node == d.ENTRY[action] and "experiment_results" not in seed
    assert seed["director_history"][0]["metrics"] == [{"score": 0}]
    if action == "tune":
        assert seed["trial_parameters"] == {"scale": 2}
        assert trial["trial_context"]["parameters"] == {"scale": 1}
        prior = {
            **trial,
            "director_history": [
                dict(action="tune", sha256=trial["trial_context"]["sha256"], parameters={"scale": 2})
            ],
        }
        assert d.validate_decision(policy, prior, choice)["action"] == "stop"
    if action == "code":
        assert seed["implementation_plans"][0]["previous_source"] == "class Run: pass"


@pytest.mark.parametrize("value", [True, None, 1, -1, 11, float("nan"), float("inf")])
def test_invalid_tuning(trial, value):
    profile = dict(director=dict(parameters={"scale": [0, 10]}))
    choice = dict(action="tune", direction="change", reason="test", changes={"scale": value})
    assert d.validate_decision(profile, trial, choice)["action"] == "stop"


@pytest.mark.parametrize("index", [None, -1, 1, True])
def test_invalid_index(trial, index):
    trial["trial_context"].update(index=index, trials=[dict(name="one")])
    assert d.ordered_decision(trial)["action"] == "stop"


def test_failed_ordered_trial(trial):
    ctx = trial["trial_context"]
    ctx.update(failure="bad", name="one", trials=[dict(name="one")])
    trial["experiment_results"] = []
    profile = dict(pipeline=dict(steps=["implement", "ideate"]))
    decision = d.decide(profile, trial)
    assert decision["repair_of"] == "one"
    _, seed = d.followup(trial, decision)
    trial.update(director_history=seed["director_history"])
    assert d.decide(profile, trial)["action"] == "ideate"
    profile["pipeline"]["steps"] = ["implement"]
    assert d.decide(profile, trial)["action"] == "stop"


def test_failed_subprocess_cannot_pass(monkeypatch):
    monkeypatch.setattr(
        validate.subprocess,
        "run",
        Mock(return_value=SimpleNamespace(returncode=2, stdout="1 passed", stderr="interrupted")),
    )
    output = validate._run_tests("pytest", "sample.py", 1)
    assert not validate._pytest_output_passed(output)
    assert "FAILED" in validate._summarize_test_failure(output)
