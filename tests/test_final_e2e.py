"""Full offline scientific graph with real providers, generated-code tests and local stores."""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace

import pytest

from configs.config import get_config
from core.application import build_initial_state, run_pipeline_graph
from core.graph import builder, checkpoints, director
from core.graph.nodes import (
    evaluate, ideate, implement, plan_implementation, propose_experiments, refine, research,
)
from core.result_identity import scoped_result_key


STAGES = [
    "research", "ideate", "refine", "propose_experiments", "plan_implementation",
    "implement", "validate", "prepare_experiment", "execute_experiment", "evaluate", "store_results",
]


@pytest.fixture
def offline_workflow(tmp_path, monkeypatch):
    # Deliberately isolate all generated scripts, checkpoints, results and tracking.
    monkeypatch.setenv("DEV_ROOT", str(tmp_path / "dev"))
    monkeypatch.setenv("MLFLOW_URI", f"sqlite:///{tmp_path / 'tracking.db'}")
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    monkeypatch.setenv("MLFLOW_DISABLE_AGENT_HINT", "1")
    get_config.cache_clear()

    worker = tmp_path / "provider.py"
    worker.write_text("""
import hashlib,json,runpy,sys
from pathlib import Path
request=json.load(sys.stdin)
assert request["api"] == "researcher/1"
method=request["method"]
args=request["params"]["args"]
with Path("calls.jsonl").open("a") as stream:
    print(json.dumps({"method":method}), file=stream)
if method == "collect":
    direction,profile,tool,state=args
    result=[{"artifact_id":"fixture:source", "source":"offline-fixture","source_type":"note",
             "title":"Held-out direct-slope experiment", "summary":"Compare a constant and linear predictor on held-out deterministic rows.",
             "metadata":{"fixture":True}}]
elif method == "contract_test":
    _,script,class_name,_=args
    expected=5 if class_name=="LinearModel" else 1
    result=f"import runpy\\n\\ndef test_predict():\\n    model=runpy.run_path({script!r})[{class_name!r}]()\\n    assert model.predict(2)=={expected!r}\\n"
elif method == "prepare_experiment":
    profile,state=args
    assert {v["class_name"] for v in state["validation_results"] if v["passed"] is True} == {"ConstantModel","LinearModel"}
    path=Path(profile["storage"]["local_results_dir"])/"heldout.csv"
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text("x,y\\n-2,-3\\n-1,-1\\n1,3\\n2,5\\n")
    result={"experiment_artifacts":[{"artifact_type":"dataset","dataset_id":"offline-heldout",
                                    "file_path":str(path),"sha256":hashlib.sha256(path.read_bytes()).hexdigest()}]}
elif method == "execute_experiment":
    profile,state=args
    import csv
    dataset=state["experiment_artifacts"][0]
    with Path(dataset["file_path"]).open() as stream:
        rows=list(csv.DictReader(stream))
    results=[]
    for impl in state["implementations"]:
        model=runpy.run_path(impl["script_path"])[impl["class_name"]]()
        mse=sum((float(row["y"])-model.predict(float(row["x"])))**2 for row in rows)/len(rows)
        results.append({"experiment_id":impl["proposal_name"],"proposal_name":impl["proposal_name"],
            "metrics":{"mse":mse}, "metric_unit":"squared", "evaluation_split":"heldout",
            "evaluation_protocol":"fixture-v1", "dataset":"offline-heldout", "seed":31,
            "evidence_status":"complete", "synthetic":True,"script_path":impl["script_path"],
            "artifact_records":[{"uri":dataset["file_path"],"sha256":dataset["sha256"]}],
            "provenance":{"provider_version":"1.0"},"report":"Synthetic offline evaluation"})
    # A failed candidate reports a seductive score but no trustworthy evidence.
    if profile.get("fixture_failure"):
        results.append({"experiment_id":"missing-trial","proposal_name":"missing-trial","metrics":{"mse":0},
                        "evidence_status":"failed","missing_evidence":["heldout predictions"],"synthetic":True,
                        "evaluation_split":"heldout","dataset":"offline-heldout"})
    result={"experiment_results":results}
else:
    raise ValueError(method)
print(json.dumps({"api":"researcher/1","result":result}))
""", encoding="utf-8")
    manifest = tmp_path / "provider.json"
    manifest.write_text(json.dumps({
        "api": "researcher/1", "version": "1.0", "command": ["{python}", worker.name],
        "methods": ["collect", "contract_test", "prepare_experiment", "execute_experiment"],
        "timeout": 20, "recovery_policy": "reconcile",
    }))
    proposals = [
        {"name": "constant", "description": "Constant predictor", "hypothesis": "Baseline",
         "dataset": "heldout", "detector": "constant"},
        {"name": "linear", "description": "Linear predictor", "hypothesis": "Correct slope",
         "dataset": "heldout", "detector": "linear"},
    ]
    plans = [
        {"proposal_name": "constant", "class_name": "ConstantModel", "method_steps": ["Return one"]},
        {"proposal_name": "linear", "class_name": "LinearModel", "method_steps": ["Return 2*x+1"]},
    ]
    profile = {
        "name": "offline-final", "pipeline": {"steps": STAGES},
        "llm": {}, "prompts": {
            **{stage: {"system": stage} for stage in STAGES},
            "research": {"system": "research-summary", "artifact_score_system": "research-score",
                         "summary_system": "research-summary"},
        },
        "research": {"tools": [{"name": "fixture", "tool": "provider",
                                "relevance_score_threshold": 1, "max_papers_to_digest": 0}]},
        "datasets": [{"name": "heldout", "description": "Deterministic offline fixture",
                      "available_detectors": ["constant", "linear"]}],
        "planning": {"required_fields": ["method_steps"]},
        "validate": {"contract_test": "fixture", "auto_run": True, "max_fix_retries": 0,
                     "test_runner": f"{sys.executable} -m pytest -q",
                     "test_output_dir": str(tmp_path / "validation")},
        "experiment_adapter": {"manifest": str(manifest)},
        "evaluation": {"primary_metric": "mse", "metric_definitions": {"mse": {
            "objective": "minimize", "unit": "squared"}}},
        "director": {"enabled": True, "skip_research": True},
        "storage": {"local_results_dir": str(tmp_path / "result")},
        "reproducibility_policy": "strict",
    }
    llm_calls = []

    class FixtureLLM:
        def __init__(self, step):
            self.step = step

        def invoke(self, messages):
            system, user = messages[0].content, messages[-1].content
            llm_calls.append(self.step)
            if self.step == "research":
                answer = json.dumps({"score": 9, "reason": "Relevant"}) if system == "research-score" else "Offline evidence supports a direct comparison."
            elif self.step in ("ideate", "refine", "propose_experiments"):
                answer = json.dumps(proposals)
            elif self.step == "plan_implementation":
                answer = json.dumps(plans)
            elif self.step == "implement":
                if '"class_name": "ConstantModel"' in user:
                    answer = "class ConstantModel:\n    def predict(self, x):\n        return 1\n"
                else:
                    answer = "class LinearModel:\n    def predict(self, x):\n        return 2*x+1\n"
            elif self.step == "evaluate":
                # Advisory LLM is deliberately wrong. The deterministic comparison wins.
                answer = json.dumps({"best_proposal": "constant", "reason": "Advisory mistake"})
            elif self.step == "director":
                answer = json.dumps({"action": "research", "direction": "try again", "reason": "Unsupported follow-up"})
            else:
                raise AssertionError(f"Unexpected external LLM request {self.step}")
            return SimpleNamespace(content=answer)

    for module in (research, ideate, refine, propose_experiments, plan_implementation, implement, evaluate, director):
        monkeypatch.setattr(module, "get_llm", lambda step, _profile=None: FixtureLLM(step))

    def calls():
        return [json.loads(line)["method"] for line in (tmp_path / "calls.jsonl").read_text().splitlines()]

    try:
        yield SimpleNamespace(profile=profile, llm_calls=llm_calls, calls=calls, tmp=tmp_path)
    finally:
        get_config.cache_clear()


@pytest.mark.parametrize("include_failure", [False, True])
def test_complete_offline_graph_and_canonical_resume(offline_workflow, include_failure):
    env = offline_workflow
    env.profile["fixture_failure"] = include_failure
    initial = build_initial_state(env.profile["name"], "Compare held-out predictors", {}, continue_loop=False)
    final = run_pipeline_graph(env.profile["name"], env.profile, initial_state=initial,
                               start_node=STAGES[0], print_results=False)
    assert final["completed_stages"] == (STAGES[:-3] if include_failure else STAGES), final.get("errors")
    assert final["pipeline_outcome"]["status"] == ("partial" if include_failure else "completed")
    assert final["research_artifacts"][0]["artifact_id"] == "fixture:source"
    assert len(final["ideas"]) == len(final["refined_ideas"]) == len(final["proposals"]) == 2
    assert len(final["implementations"]) == len(final["validation_results"]) == 2
    assert all(result["passed"] is True for result in final["validation_results"])
    assert final["errors"] == []
    comparison = final["evaluation_summary"]
    assert comparison["best_proposal"] == "linear" and comparison["best_metric_value"] == 0
    assert comparison["llm_analysis"]["best_proposal"] == "constant"
    assert comparison["metric_comparison"]["eligible_count"] == 2
    assert comparison["metric_comparison"]["excluded_count"] == int(include_failure)
    assert comparison["metric_comparison"]["objective"] == "minimize"
    if include_failure:
        assert final["experiment_results"][-1]["evidence_status"] == "failed"
    assert len(final["trial_reproducibility"]) == 2 + int(include_failure)
    assert director.decide(env.profile, final)["action"] == "stop"
    assert env.calls() == ["collect", "contract_test", "contract_test", "prepare_experiment", "execute_experiment"]

    folder = env.tmp / "dev/state" / env.profile["name"] / "runs"
    checkpoint = folder / final["checkpoint_run_id"] / "after_evaluate.json"
    snapshot = json.loads(checkpoint.read_text())
    checkpoints.verify(snapshot, env.profile["name"], checkpoint, "evaluate")
    snapshot["resume_completed_stages"] = snapshot["completed_stages"]
    original = checkpoint.read_bytes()
    # Skip all previous provider and LLM calls; canonical store replay must
    # retain one record per accepted trial and one logical origin across resume.
    old_calls, old_llm = env.calls(), list(env.llm_calls)
    resumed = run_pipeline_graph(env.profile["name"], env.profile, initial_state=snapshot,
                                 start_node="store_results", print_results=False)
    assert checkpoint.read_bytes() == original
    assert env.calls() == old_calls and env.llm_calls == old_llm
    assert resumed["checkpoint_run_id"] != final["checkpoint_run_id"]
    assert resumed["checkpoint_origin_run_id"] == final["checkpoint_origin_run_id"]
    assert resumed["checkpoint_parent_run_id"] == final["checkpoint_run_id"]
    assert resumed["errors"] == []
    assert resumed["pipeline_outcome"]["status"] == ("partial" if include_failure else "completed")
    if include_failure:
        assert "execute_experiment" not in resumed["completed_stages"]
        assert "store_results" not in resumed["completed_stages"]
    assert resumed["stored_result_ids"] == final["stored_result_ids"]

    db_path = env.tmp / "result/scoped-results.db"
    with sqlite3.connect(db_path) as db:
        rows = [json.loads(row[0]) for row in db.execute("select doc from records")]
    assert len(rows) == 2 + int(include_failure)
    names = ["constant", "linear"] + (["missing-trial"] if include_failure else [])
    assert {row["record_id"] for row in rows} == {
        scoped_result_key(env.profile["name"], final["checkpoint_origin_run_id"], name)
        for name in names
    }
    assert all(row["framework_reproducibility"]["scope"] == "trial" for row in rows)
    assert len((env.tmp / "result/results.jsonl").read_text().splitlines()) == 2 + int(include_failure)


def test_ordered_director_refuses_failed_gate_from_real_result_shape():
    state = {"trial_context": {"id": "candidate", "index": 0,
                               "trials": [{"name": "candidate", "gate": "passed"}, {"name": "dependent"}]},
             "experiment_results": [{"experiment_id": "candidate", "evidence_status": "failed",
                                     "metrics": {"passed": 1}, "missing_evidence": ["test predictions"]}]}
    assert director.ordered_decision(state)["action"] == "stop"
    state["experiment_results"][0].update(evidence_status="complete", missing_evidence=[])
    assert director.ordered_decision(state)["action"] == "advance"
    state["experiment_results"][0]["metrics"]["passed"] = 0
    assert director.ordered_decision(state)["action"] == "close_branch"


def test_partial_execution_can_recover_by_replaying_failed_stage(tmp_path, monkeypatch):
    monkeypatch.setenv("DEV_ROOT", str(tmp_path / "dev"))
    get_config.cache_clear()
    worker = tmp_path / "recover.py"
    worker.write_text("""
import json,sys
from pathlib import Path
request=json.load(sys.stdin)
assert request["method"]=="execute_experiment"
marker=Path("attempted")
recovered=marker.exists()
marker.touch()
result={"experiment_results":[{"experiment_id":"retry", "proposal_name":"retry",
        "metrics":{"score":1}, "evidence_status":"complete" if recovered else "failed"}]}
print(json.dumps({"api":"researcher/1","result":result}))
""")
    manifest = tmp_path / "recover.json"
    manifest.write_text(json.dumps({"api":"researcher/1", "command":["{python}",worker.name],
                                    "methods":["execute_experiment"], "timeout":10}))
    profile = {"name":"recover-offline", "pipeline":{"steps":["execute_experiment"]},
               "experiment_adapter":{"manifest":str(manifest)},
               "storage":{"local_results_dir":str(tmp_path / "result")},
               "reproducibility_policy":"strict"}
    try:
        initial = build_initial_state(profile["name"], "Recover evidence", {}, continue_loop=False)
        failed = run_pipeline_graph(profile["name"], profile, initial_state=initial,
                                    start_node="execute_experiment", print_results=False)
        assert failed["pipeline_outcome"]["status"] == "partial"
        assert failed["completed_stages"] == []
        checkpoint = tmp_path / "dev/state" / profile["name"] / "runs" / failed["checkpoint_run_id"] / "after_execute_experiment.json"
        snapshot = json.loads(checkpoint.read_text())
        checkpoints.verify(snapshot, profile["name"], checkpoint, "execute_experiment")
        snapshot["resume_completed_stages"] = snapshot["completed_stages"]
        recovered = run_pipeline_graph(profile["name"], profile, initial_state=snapshot,
                                       start_node="execute_experiment", print_results=False)
        assert recovered["pipeline_outcome"]["status"] == "completed"
        assert recovered["completed_stages"] == ["execute_experiment"]
        assert recovered["checkpoint_origin_run_id"] == failed["checkpoint_origin_run_id"]
        assert recovered["checkpoint_parent_run_id"] == failed["checkpoint_run_id"]
        assert recovered["experiment_results"][0]["evidence_status"] == "complete"
    finally:
        get_config.cache_clear()
