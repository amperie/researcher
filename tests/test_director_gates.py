import json
from unittest.mock import Mock

import pytest
from tests.test_decision_paths import trial, d


def test_branch_diagnostics_are_independent(trial, monkeypatch):
    profile = dict(director=dict(instructions="review", diagnostics={"quality": {"check": "measure"}}))
    model = Mock()
    monkeypatch.setattr(d, "get_llm", lambda *_: model)
    trial["trial_context"].update(
        name="first", trials=[dict(name="first", gate="quality"), dict(name="next")]
    )
    metrics = trial["experiment_results"][0]["metrics"]
    assert d.decide(profile, trial)["action"] == "stop"
    metrics["quality"] = 1
    node, seed = d.followup(trial, d.decide(profile, trial))
    assert node == "prepare_experiment" and seed["trial_index"] == 1
    metrics["quality"] = 0
    model.invoke.return_value.content = json.dumps(
        dict(action="diagnose", diagnostic="unknown", reason="test")
    )
    assert d.decide(profile, trial)["action"] == "stop"
    assert model.invoke.call_count == 2
    model.invoke.return_value.content = json.dumps(dict(action="diagnose", diagnostic="check", reason="test"))
    node, seed = d.followup(trial, d.decide(profile, trial))
    assert node == "execute_experiment" and seed["diagnostic"] == "check"
    assert "experiment_results" not in seed
    assert d.decide(profile, dict(trial, **seed))["action"] == "stop"
    model.invoke.return_value.content = '{"action":"stop","reason":"enough"}'
    assert "enough" in d.decide(profile, trial)["reason"]
    model.invoke.side_effect = TimeoutError
    assert d.decide(profile, trial)["action"] == "stop"


def test_recovery_budgets(trial):
    policy = dict(director=dict(enabled=True, fit_timeout_retries=5))
    retry = d.timeout_decision(policy, "fit", 0, 3600)
    assert retry["action"] == "resume_fit" and retry["timeout"] == 7200
    stop = d.timeout_decision(policy, "fit", 1, 7200)
    assert stop["action"] == d.timeout_decision(policy, "eval", 0, 1)["action"] == "stop"
    trial["trial_context"]["timeout_decision"] = stop
    assert d.decide(policy, trial) == stop
    assert d.decide(policy, dict(planning_error="bad"))["action"] == "stop"
    assert d.decide(policy, {})["action"] == "stop"
    trial.update(implementation_plans=[{"class_name": "Fit"}])
    assert d.implementation_decision(trial, "error")["action"] == "retry_implementation"
    trial["implementation_retry"] = True
    assert d.implementation_decision(trial, "error")["action"] == "stop"


@pytest.mark.parametrize("action", ["research", "code", "validate", "redesign", "ideate", []])
def test_block_invalid_transitions(trial, action):
    ctx = trial["trial_context"]
    if action == "code":
        ctx["sha256"] = "changed"
    trial.update(
        refined_ideas=[],
        director_history=[
            {},
            dict(action="validate", sha256=ctx["sha256"], parameters=ctx["parameters"], direction="again"),
        ],
    )
    decision = dict(action=action, direction="again", reason="test")
    assert d.validate_decision(dict(director=dict(skip_research=True)), trial, decision)["action"] == "stop"
