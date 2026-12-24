import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest

from core.graph.nodes import (
    create_dataset,
    create_model,
    ideate,
    implement,
    methods,
    plan_implementation as plan,
    propose_experiments as propose,
    rank_next_steps as rank,
    refine,
    research,
    run_experiment,
    validate,
)


def replies(*values):
    llm = Mock()
    llm.invoke.side_effect = [
        SimpleNamespace(content=v if isinstance(v, str) else json.dumps(v)) for v in values
    ]
    return llm


@pytest.fixture
def workflow(monkeypatch, minimal_profile, tmp_path):
    profile = minimal_profile
    # A minimal legacy module, independent of whether CPython ships its test suite.
    monkeypatch.setitem(sys.modules, "fixture_adapter", ModuleType("fixture_adapter"))
    profile.update(
        experiment_adapter="fixture_adapter",
        implementation_examples=[dict(path=str(tmp_path / "demo.py"))],
        validate=dict(
            test_output_dir=str(tmp_path),
            test_runner=sys.executable
            + " -m pytest --rootdir="
            + str(tmp_path)
            + " --confcutdir="
            + str(tmp_path),
        ),
    )
    (tmp_path / "demo.py").write_text("class Demo: pass")
    monkeypatch.setattr(implement, "_script_cache_dir", lambda _: tmp_path)

    def model(module, *messages):
        llm = replies(*messages)
        monkeypatch.setattr(module, "get_llm", lambda *a, **kw: llm)
        monkeypatch.setattr(module, "get_prompt", lambda *a, **kw: "test instructions", raising=False)
        monkeypatch.setattr(module, "persist_memory_records_for_state", Mock(), raising=False)
        return llm

    return profile, model


def test_research_to_validation(workflow, monkeypatch):
    profile, model = workflow
    state = dict(profile_name="test", research_direction="compare means")
    paper = dict(title="A", source_type="paper", text="evidence", metadata=dict(arxiv_id="1"))
    monkeypatch.setattr(research, "load_research_tool", lambda _: lambda *args: [paper])
    monkeypatch.setattr(research, "load_cached_digest", lambda _: None)
    monkeypatch.setattr(research, "download_paper_text", lambda _: "full paper")
    monkeypatch.setattr(research, "save_digest", Mock())
    model(research, {"score": 9}, "evidence", "evidence")
    state.update(research.research_node(state, profile))
    assert state["research_summary"] and state["paper_digests"]
    item = dict(name="Mean", description="mean", hypothesis="reduces error", dataset="test_dataset")
    for module, key in [(ideate, "ideas"), (refine, "refined_ideas"), (propose, "proposals")]:
        model(module, [item])
        state.update(getattr(module, module.__name__.split(".")[-1] + "_node")(state, profile))
        assert state[key][0]["name"] == "Mean"
    model(plan, [dict(proposal_name="Mean", class_name="Estimate", steps=["average"])])
    state.update(plan.plan_implementation_node(state, profile))
    assert state["implementation_plans"][0]["class_name"] == "Estimate"
    source = "class Estimate:\n    def run(self, x): return sum(x)/len(x)"
    llm = model(implement, "class Wrong: pass", source)
    state.update(implement.implement_node(state, profile))
    path = Path(state["implementations"][0]["script_path"])
    assert llm.invoke.call_count == 2 and "class Estimate" in path.read_text()
    assert implement.implement_node(state, profile)["implementations"]
    assert llm.invoke.call_count == 2
    model(validate, "from Estimate import Estimate\ndef test_average(): assert Estimate().run([2,4])==3")
    result = validate.validate_node(state, profile)["validation_results"][0]
    assert result["passed"], result


@pytest.mark.parametrize(
    "module,key",
    [
        (ideate, "ideas"),
        (refine, "refined_ideas"),
        (propose, "proposals"),
        (plan, "implementation_plans"),
        (implement, "implementations"),
    ],
)
def test_failed_generation(workflow, module, key):
    profile, model = workflow
    model(module, "bad", "bad", "bad")
    item = dict(name="A", class_name="Test", proposal_name="A")
    state = dict(
        research_direction="question",
        ideas=[item],
        refined_ideas=[item],
        proposals=[item],
        implementation_plans=[item],
    )
    fn = getattr(module, module.__name__.split(".")[-1] + "_node")
    out = fn(state, profile)
    assert out.get("errors") or out.get("planning_error")
    if module is refine:
        assert out[key] == state["ideas"]
    elif module is implement:
        assert not out[key][0]["script_path"]
    else:
        assert not out.get(key)


def test_methods_resume_repair():
    config = dict(imports="", entry="run(self, x)", instructions="Generate", base="object")
    specs = [dict(signature=f"{k}(self, x)", contract="int -> int") for k in ("double", "run")]
    llm = replies([], specs, "def double(self, x): return x+x", "def run(self, x): return self.double(x)")
    progress = {}
    source = methods.generate(llm, "double", "Example", config, progress)
    assert methods.generate(Mock(), "double", "Example", config, progress) == source
    updated = methods.repair_method(
        replies("def run(self, x): return self.double(x)+1"), source, "wrong", specs, config
    )
    assert "return self.double(x)+1" in updated and "return x+x" in updated
    for sig in ["fn(x)", "fn(self,x=0)", "__call__(self)"]:
        with pytest.raises(ValueError):
            methods._signature(sig)


def test_rank_modes(workflow):
    profile, model = workflow
    profile["next_steps"] = {"max_selected": 1}
    model(rank, "oops", [{"candidate_id": "step_2"}])
    state = dict(
        next_steps=[{"title": v} for v in ("first", "second", "second", "", "same")],
        research_direction="same",
    )
    assert rank.rank_next_steps_node(state, profile)["next_steps"] == [{"title": "second"}]
    model(rank, "oops", "oops")
    assert len(rank.rank_next_steps_node(state, profile)["next_steps"]) == 1
    profile["scientific_research"] = True
    state["next_steps"][0].update(
        expected_information_gain=1, scientific_relevance=1, feasibility=1, estimated_gpu_minutes=1
    )
    assert rank.rank_next_steps_node(state, profile)["next_steps"][0]["title"] == "first"
    profile["next_steps"]["min_parent_metric"] = 1
    assert not rank.rank_next_steps_node(state, profile)["next_steps"]


@pytest.mark.parametrize("failure", [False, True])
def test_adapter_stages(workflow, monkeypatch, failure):
    profile, _ = workflow
    adapter = Mock()
    state = dict(
        proposals=[dict(name="one")],
        implementations=[dict(proposal_name="one")],
        datasets=[dict(proposal_name="one")],
        experiment_results=[dict(proposal_name="one")],
    )
    for module, method, key in [
        (create_dataset, "create_dataset", "datasets"),
        (run_experiment, "run_experiment", "experiment_results"),
        (create_model, "train_model", "models"),
    ]:
        monkeypatch.setattr(module, "load_adapter", lambda *_: adapter)
        monkeypatch.setattr(module, "persist_memory_records_for_state", Mock(), raising=False)
        fn = getattr(module, module.__name__.split(".")[-1] + "_node")
        assert not fn({}, profile)[key]
        assert not fn(state, {})[key]
        getattr(adapter, method).side_effect = [
            RuntimeError("offline") if failure else dict(proposal_name="one", metrics={"score": 1})
        ]
        result = fn(state, profile)
        assert getattr(adapter, method).called
        if failure:
            assert result["errors"]
        else:
            assert result[key][0]["proposal_name"] == "one"
            state.update(result)
