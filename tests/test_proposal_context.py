from types import SimpleNamespace
from unittest.mock import Mock
from core.graph.nodes import evaluate, propose_next_steps
from core.graph.nodes.proposal_context import proposal_context


def test_prior_trial_and_hypothesis_reach_both_reviewers(monkeypatch):
    state = dict(proposals=[dict(hypothesis="test hypothesis")],
                 director_history=[dict(trial_name="prior trial", metrics=[{"accuracy": 0.25}])],
                 experiment_results=[dict(experiment_id="second", metrics={"accuracy": 0.42})])
    assert proposal_context(state, {}) == ""
    profile = dict(evaluation=dict(primary_metric="accuracy", include_proposal_context=True))
    for module, node, response in [
        (evaluate, evaluate.evaluate_node, '{"summary":"test evaluation"}'),
        (propose_next_steps, propose_next_steps.propose_next_steps_node, '[{"title":"test followup"}]'),
    ]:
        llm = Mock()
        llm.invoke.return_value = SimpleNamespace(content=response)
        monkeypatch.setattr(module, "get_llm", lambda *args, llm=llm: llm)
        monkeypatch.setattr(module, "get_prompt", lambda *args: "review")
        monkeypatch.setattr(module, "persist_memory_records_for_state", Mock())
        state.update(node(state, profile))
        prompt = llm.invoke.call_args.args[0][-1].content
        assert all(term in prompt for term in ["test hypothesis", "prior trial", "0.25", "0.42"])
    assert "test evaluation" in prompt
    assert state["next_steps"][0]["title"] == "test followup"
