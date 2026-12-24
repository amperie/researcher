"""Real subprocess stage-policy contract and bounded built-in guards."""
import json
import subprocess
from unittest.mock import Mock

import pytest

from core.graph import builder, checkpoints
from core.graph.director import decide
from researcher import CampaignJournal, ContractError


@pytest.fixture
def policy_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(builder, "dev_path", lambda *parts: tmp_path.joinpath(*parts))
    # Real worker, no framework imports. Effects/readiness depend only on public
    # request context. A log provides independent invocation-count evidence.
    worker = tmp_path / "worker.py"
    worker.write_text("""import json,sys,time
from pathlib import Path
q=json.load(sys.stdin)
p=q['params']; config=p['config']; context=p['context']
with Path('calls.jsonl').open('a') as f:f.write(json.dumps(context)+'\\n')
if config.get('sleep'):time.sleep(config['sleep'])
if config.get('exit'):raise SystemExit(4)
if config.get('unsafe'):result={'_stage_retry':{'no_effect':False,'reason':'unknown effects'}}
elif context.get('attempt',1)<=config.get('retry_until',0):
    result={'_stage_retry':{'no_effect':True,'reason':'not dispatched'}}
else:result=config.get('result',{'value':7})
print(json.dumps({'api':'researcher/1','result':result}))""")
    manifest = tmp_path / "provider.json"
    manifest.write_text(json.dumps(dict(api="researcher/1", command=["{python}", "worker.py"],
                                        methods=["run"], recovery_policy="reconcile", timeout=4)))
    def definition(**kwargs):
        return {**dict(api="researcher/stage/1", manifest=str(manifest), method="run", outputs=["value"]), **kwargs}
    return {"name": "policy_fixture", "pipeline": {"steps": [], "extensions": {}}}, definition


def add(profile, stage, definition):
    profile["pipeline"]["steps"].append(stage)
    profile["pipeline"]["extensions"][stage] = definition


def calls(tmp_path):
    path = tmp_path / "calls.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def test_forward_branch_with_optional_extension(policy_profile, tmp_path):
    profile, definition = policy_profile
    choose = dict(on="skip", when_true="finish", when_false="$next")
    add(profile, "choose", definition(outputs=["skip"], output_types={"skip": "boolean"}, transition=choose,
                                      config={"result": {"skip": True}}))
    add(profile, "optional", definition(after=["choose"]))
    add(profile, "finish", definition(after=["choose"], consumes=["choose"]))
    result = builder.build_graph(profile).invoke({})
    assert result["completed_stages"] == ["choose", "finish"]
    assert result["pipeline_outcome"]["status"] == "completed"
    assert result["extension_metadata"]["choose"]["route"] == "finish"
    assert [row["stage"] for row in calls(tmp_path)] == ["choose", "finish"]
    profile["pipeline"]["extensions"]["choose"]["config"]["result"]["skip"] = False
    result = builder.build_graph(profile).invoke({})
    assert result["completed_stages"] == ["choose", "optional", "finish"]
    assert [row["stage"] for row in calls(tmp_path)][2:] == ["choose", "optional", "finish"]


def test_early_stop_does_not_claim_pipeline_complete(policy_profile, tmp_path):
    from core.application import run_iterations, run_pipeline_graph
    profile, definition = policy_profile
    add(profile, "gate", definition(outputs=["ready"], output_types={"ready": "boolean"},
                                      transition={"on": "ready", "when_true": "$next", "when_false": "$end"},
                                      config={"result": {"ready": False}}))
    add(profile, "finish", definition())
    result = builder.build_graph(profile).invoke({})
    assert result["completed_stages"] == ["gate"]
    assert result["pipeline_outcome"]["status"] == "stopped"
    assert [row["stage"] for row in calls(tmp_path)] == ["gate"]
    next_seeds = Mock(side_effect=AssertionError("Stopped pipeline must not advance"))
    reports = []
    run_iterations("policy_fixture", profile, seed={"research_direction": "check"}, start_node="gate",
                   run_mode="loop", campaign_state={}, run_graph=run_pipeline_graph,
                   reporter=lambda state, _: reports.append(state),
                   next_loop_seed=next_seeds, emit=lambda *_: None, write_snapshot=lambda *_: None)
    assert len(reports) == 1 and reports[0]["pipeline_outcome"]["status"] == "stopped"
    next_seeds.assert_not_called()


@pytest.mark.parametrize("mutation,expected", [
    ("cycle", "no cycles"), ("missing", "later stage"), ("wrong_predicate", "required boolean"),
    ("optional_predicate", "required boolean"), ("dependency", "not guaranteed"),
    ("built_in", "cannot skip built-in"), ("unreachable", "unreachable"),
    ("retry_type", "retry"), ("retry_policy", "retry"), ("timeout", "provider timeout"),
    ("evidence_key", "declared outputs"), ("evidence_type", "numeric output_type"),
])
def test_invalid_extension_policy_preflight_has_no_effects(policy_profile, tmp_path, mutation, expected):
    profile, definition = policy_profile
    add(profile, "choose", definition(outputs=["skip"], output_types={"skip": "boolean"},
                                      transition={"on": "skip", "when_true": "finish", "when_false": "$next"}))
    add(profile, "optional", definition())
    add(profile, "finish", definition())
    stage = profile["pipeline"]["extensions"]["choose"]
    if mutation == "cycle":
        stage["transition"]["when_true"] = "choose"
    elif mutation == "missing":
        stage["transition"]["when_true"] = "absent"
    elif mutation == "wrong_predicate":
        stage["output_types"]["skip"] = "number"
    elif mutation == "optional_predicate":
        stage["outputs"] = ["value"]
        stage["optional_outputs"] = ["skip"]
    elif mutation == "dependency":
        profile["pipeline"]["extensions"]["finish"]["consumes"] = ["optional"]
    elif mutation == "built_in":
        profile["pipeline"]["steps"][1] = "validate"
    elif mutation == "unreachable":
        stage["transition"]["when_false"] = "finish"
    elif mutation == "retry_type":
        stage["retry"] = {"max_attempts": True, "on": "explicit_no_effect"}
    elif mutation == "retry_policy":
        stage["retry"] = {"max_attempts": 2, "on": "timeout"}
    elif mutation == "timeout":
        stage["timeout"] = 5
    elif mutation == "evidence_key":
        stage["evidence"] = {"unknown": {"kind": "data", "description": "not declared"}}
    elif mutation == "evidence_type":
        stage["evidence"] = {"skip": {"kind": "metric", "description": "not numeric"}}
    with pytest.raises(ContractError, match=expected):
        builder.build_graph(profile)
    assert calls(tmp_path) == []
    assert not (tmp_path / "state").exists()


def _resume(profile, tmp_path, stage):
    from main import _load_resume_snapshot
    source = next((tmp_path / "state" / "policy_fixture" / "runs").glob("*/after_run_start.json"))
    return _load_resume_snapshot("policy_fixture", profile, stage, str(source)), source


def test_explicit_no_effect_retries_preserve_budget_and_result_across_resume(policy_profile, tmp_path):
    profile, definition = policy_profile
    add(profile, "measure", definition(retry={"max_attempts": 3, "on": "explicit_no_effect"},
                                       output_types={"value": "number"}, timeout=2,
                                       evidence={"value": {"kind": "metric", "description": "Held-out error",
                                                           "unit": "MAE", "objective": "minimize"}},
                                       config={"retry_until": 2}))
    graph = builder.build_graph(profile)
    result = graph.invoke({})
    assert result["extensions"] == {"measure": {"value": 7}}
    assert result["extension_metadata"]["measure"]["attempts"] == 3
    assert result["extension_metadata"]["measure"]["evidence"]["value"]["objective"] == "minimize"
    assert result["extension_metadata"]["measure"]["retry_reasons"] == ["not dispatched"] * 2
    first_calls = calls(tmp_path)
    assert [row["attempt"] for row in first_calls] == [1, 2, 3]
    assert len({row["idempotency_key"] for row in first_calls}) == 1
    seed, _ = _resume(profile, tmp_path, "measure")
    resumed = graph.invoke(seed)
    assert resumed["extensions"] == result["extensions"]
    assert resumed["extension_metadata"] == result["extension_metadata"]
    assert calls(tmp_path) == first_calls
    # An actual policy change is a distinct contract, not a replay of old outputs.
    profile["pipeline"]["extensions"]["measure"]["timeout"] = 3
    with pytest.raises(ValueError, match="different campaign"):
        builder.build_graph(profile).invoke(seed)
    assert calls(tmp_path) == first_calls


def test_exhausted_retry_budget_is_durable(policy_profile, tmp_path):
    profile, definition = policy_profile
    add(profile, "measure", definition(retry={"max_attempts": 2, "on": "explicit_no_effect"},
                                       config={"retry_until": 5}))
    graph = builder.build_graph(profile)
    with pytest.raises(ContractError, match="budget exhausted"):
        graph.invoke({})
    seed, _ = _resume(profile, tmp_path, "measure")
    with pytest.raises(ContractError, match="budget exhausted"):
        graph.invoke(seed)
    first_calls = calls(tmp_path)
    assert len(first_calls) == 2
    path = next((tmp_path / "state" / "policy_fixture" / "runs").glob("*/extension_journals/measure.db"))
    assert CampaignJournal(path).pending() is None
    assert CampaignJournal(path).snapshot()[1]["outcome"] == "retry_exhausted"


@pytest.mark.parametrize("config,error", [
    ({"unsafe": True}, ContractError), ({"exit": True}, RuntimeError),
    ({"sleep": 2}, subprocess.TimeoutExpired)
])
def test_unknown_effects_are_never_retried(policy_profile, tmp_path, config, error):
    profile, definition = policy_profile
    add(profile, "measure", definition(retry={"max_attempts": 5, "on": "explicit_no_effect"},
                                       timeout=1, config=config))
    with pytest.raises(error):
        builder.build_graph(profile).invoke({})
    assert len(calls(tmp_path)) == 1
    path = next((tmp_path / "state" / "policy_fixture" / "runs").glob("*/extension_journals/measure.db"))
    assert CampaignJournal(path).pending() is not None


def test_no_retry_policy_does_not_accept_retry_signal(policy_profile, tmp_path):
    profile, definition = policy_profile
    add(profile, "measure", definition(config={"retry_until": 1}))
    with pytest.raises(ContractError, match="output contract mismatch"):
        builder.build_graph(profile).invoke({})
    assert len(calls(tmp_path)) == 1
    assert "attempt" not in calls(tmp_path)[0]


@pytest.mark.parametrize("step,budget,patch,recommended", [
    ("plan_implementation", 3, {"planning_attempt": 1, "planning_error": "retry", "implementation_plans": []}, "retry"),
    ("implement", 2, {"implementation_decision": {"action": "retry_implementation", "reason": "retry"},
                      "implementation_retry": False}, "retry_implementation"),
])
def test_director_loop_guard_cannot_be_reset_by_provider(step, budget, patch, recommended, tmp_path, monkeypatch):
    from core.plugins import loader
    monkeypatch.setattr(builder, "dev_path", lambda *parts: tmp_path.joinpath(*parts))
    profile = {"name": "policy_fixture", "scientific_research": True, "director": {"enabled": True},
               "pipeline": {"steps": [step, "validate"]}}
    def override(stage, state, _):
        # Override tries to renew provider-owned retry flags and our own counts.
        state["stage_visits"][stage] = 0
        return {**patch, "stage_visits": {}}
    adapter = Mock()
    adapter.stage_override.side_effect = override
    adapter.save_snapshot.return_value = {"provided": True}
    monkeypatch.setattr(loader, "load_adapter", lambda _: adapter)
    result = builder.build_graph(profile).invoke({"scientific_state": {"provided": True},
                                                   "proposals": [{}], "implementation_plans": [{}]})
    assert adapter.stage_override.call_count == budget
    assert result["stage_visits"][step] == budget
    assert result["pipeline_outcome"]["recommended_action"] == recommended
    assert result["pipeline_outcome"]["actual_action"] == "stop"
    assert result["pipeline_outcome"]["status"] == "stopped"
    assert result["completed_stages"] == []


def test_director_does_not_recommend_unconfigured_followup(monkeypatch):
    from core.graph import director
    state = {"experiment_results": [{"metrics": {"score": 0}}]}
    profile = {"director": {"instructions": "test"}, "pipeline": {"steps": ["evaluate"]}}
    model = Mock()
    model.invoke.return_value.content = json.dumps({"action": "research", "direction": "new idea", "reason": "score"})
    monkeypatch.setattr(director, "get_llm", lambda *_: model)
    decision = decide(profile, state)
    assert decision["action"] == decision["actual_action"] == "stop"
    assert decision["recommended_action"] == "research"


def test_checkpoint_metadata_shape_verified_before_resume(tmp_path):
    state = checkpoints.begin({})
    state["stage_visits"] = {"measure": True}
    path = checkpoints.write_explicit(tmp_path / "bad.json", "measure", "demo", state)
    payload = json.loads(path.read_text())
    with pytest.raises(ValueError, match="visit counts"):
        checkpoints.verify(payload, "demo", path)
    state["stage_visits"] = {"measure": 1}
    state["extensions"] = {"measure": {}}
    state["extension_metadata"] = {"measure": {"attempts": 2, "retry_reasons": [], "evidence": {}}}
    path = checkpoints.write_explicit(tmp_path / "bad.json", "measure", "demo", state)
    with pytest.raises(ValueError, match="execution report"):
        checkpoints.verify(json.loads(path.read_text()), "demo", path)


def test_resume_cannot_bypass_custom_stop_before_supervisor(policy_profile, tmp_path, monkeypatch):
    from main import _load_resume_snapshot
    from core.application import run_pipeline_graph
    from core.plugins import loader
    profile, definition = policy_profile
    add(profile, "gate", definition(outputs=["ready"], output_types={"ready": "boolean"},
                                      transition={"on": "ready", "when_true": "$next", "when_false": "$end"},
                                      config={"result": {"ready": False}}))
    add(profile, "finish", definition())
    original = builder.build_graph(profile).invoke({})
    checkpoint = tmp_path / "state" / "policy_fixture" / "runs" / original["checkpoint_run_id"] / "after_gate.json"
    seed = _load_resume_snapshot("policy_fixture", profile, "finish", str(checkpoint))
    profile.update(scientific_research=True)
    profile["pipeline"]["custom_stage_supervision"] = True
    adapter = Mock()
    monkeypatch.setattr(loader, "load_adapter", lambda _: adapter)
    with pytest.raises(ContractError, match="does not authorize"):
        run_pipeline_graph("policy_fixture", profile, initial_state=seed, start_node="finish",
                           write_snapshot=lambda *_: None, print_results=False)
    adapter.begin_loop.assert_not_called()
    assert [row["stage"] for row in calls(tmp_path)] == ["gate"]


def test_resume_at_actual_branch_successor_preserves_evidence(policy_profile, tmp_path):
    from main import _load_resume_snapshot
    profile, definition = policy_profile
    add(profile, "gate", definition(outputs=["skip"], output_types={"skip": "boolean"},
                                      transition={"on": "skip", "when_true": "finish", "when_false": "$next"},
                                      config={"result": {"skip": True}}))
    add(profile, "optional", definition())
    add(profile, "finish", definition(after=["gate"], consumes=["gate"]))
    original = builder.build_graph(profile).invoke({})
    checkpoint = tmp_path / "state" / "policy_fixture" / "runs" / original["checkpoint_run_id"] / "after_gate.json"
    seed = _load_resume_snapshot("policy_fixture", profile, "finish", str(checkpoint))
    with pytest.raises(ContractError, match="does not authorize"):
        builder.build_graph(profile, start_node="optional", resume_state=seed)
    result = builder.build_graph(profile, start_node="finish", resume_state=seed).invoke(seed)
    assert result["completed_stages"] == ["gate", "finish"]
    assert result["extension_metadata"]["gate"] == original["extension_metadata"]["gate"]
    # The first full run committed finish too; obtaining evidence at its accepted
    # successor recovers that committed result without another provider dispatch.
    assert [row["stage"] for row in calls(tmp_path)] == ["gate", "finish"]


def test_branch_checkpoint_pending_supervisor_persistence_must_replay_branch(policy_profile, tmp_path, monkeypatch):
    from main import _load_resume_snapshot
    from core.plugins import loader
    profile, definition = policy_profile
    profile["scientific_research"] = True
    profile["pipeline"]["custom_stage_supervision"] = True
    add(profile, "gate", definition(outputs=["ready"], output_types={"ready": "boolean"},
                                      transition={"on": "ready", "when_true": "$next", "when_false": "$end"},
                                      config={"result": {"ready": True}}))
    add(profile, "finish", definition())
    adapter = Mock()
    adapter.save_snapshot.side_effect = OSError("injected persistence failure")
    monkeypatch.setattr(loader, "load_adapter", lambda _: adapter)
    with pytest.raises(OSError, match="persistence failure"):
        builder.build_graph(profile).invoke({"scientific_state": {"exists": True}})
    checkpoint = next((tmp_path / "state" / "policy_fixture" / "runs").glob("*/after_gate.json"))
    seed = _load_resume_snapshot("policy_fixture", profile, "finish", str(checkpoint))
    with pytest.raises(ContractError, match="not complete"):
        builder.build_graph(profile, start_node="finish", resume_state=seed)
    adapter.save_snapshot.side_effect = None
    adapter.save_snapshot.return_value = {"exists": True}
    result = builder.build_graph(profile, start_node="gate", resume_state=seed).invoke(seed)
    assert result["completed_stages"] == ["gate", "finish"]
    assert [row["stage"] for row in calls(tmp_path)] == ["gate", "finish"]


def test_replayed_run_start_checkpoint_cannot_erase_custom_stop(policy_profile, tmp_path):
    from main import _load_resume_snapshot
    profile, definition = policy_profile
    add(profile, "gate", definition(outputs=["ready"], output_types={"ready": "boolean"},
                                    transition={"on": "ready", "when_true": "$next", "when_false": "$end"},
                                    config={"result": {"ready": False}}))
    add(profile, "finish", definition())
    original = builder.build_graph(profile).invoke({})
    folder = tmp_path / "state" / "policy_fixture" / "runs"
    previous = folder / original["checkpoint_run_id"] / "after_gate.json"
    replay_seed = _load_resume_snapshot("policy_fixture", profile, "gate", str(previous))
    replayed = builder.build_graph(profile, start_node="gate", resume_state=replay_seed).invoke(replay_seed)
    assert replayed["pipeline_outcome"]["status"] == "stopped"
    start_snapshot = folder / replayed["checkpoint_run_id"] / "after_run_start.json"
    forged_entry = _load_resume_snapshot("policy_fixture", profile, "finish", str(start_snapshot))
    assert forged_entry["pipeline_outcome"] == {}
    with pytest.raises(ContractError, match="does not authorize"):
        builder.build_graph(profile, start_node="finish", resume_state=forged_entry)
    assert [row["stage"] for row in calls(tmp_path)] == ["gate"]


def test_later_checkpoint_cannot_start_within_skipped_interval(policy_profile, tmp_path):
    from main import _load_resume_snapshot
    profile, definition = policy_profile
    add(profile, "gate", definition(outputs=["skip"], output_types={"skip": "boolean"},
                                    transition={"on": "skip", "when_true": "finish", "when_false": "$next"},
                                    config={"result": {"skip": True}}))
    add(profile, "optional", definition())
    add(profile, "finish", definition())
    original = builder.build_graph(profile).invoke({})
    checkpoint = tmp_path / "state" / "policy_fixture" / "runs" / original["checkpoint_run_id"] / "after_finish.json"
    seed = _load_resume_snapshot("policy_fixture", profile, "optional", str(checkpoint))
    with pytest.raises(ContractError, match="does not authorize"):
        builder.build_graph(profile, start_node="optional", resume_state=seed)
    assert [row["stage"] for row in calls(tmp_path)] == ["gate", "finish"]


def test_first_resumed_entry_preflight_does_not_call_supervisor(policy_profile, tmp_path, monkeypatch):
    from core.application import run_pipeline_graph
    from core.plugins import loader
    profile, definition = policy_profile
    profile["scientific_research"] = True
    profile["pipeline"]["custom_stage_supervision"] = True
    add(profile, "prepare", definition())
    add(profile, "finish", definition(after=["prepare"], consumes=["prepare"]))
    adapter = Mock()
    monkeypatch.setattr(loader, "load_adapter", lambda _: adapter)
    with pytest.raises(ContractError, match="prerequisites not completed"):
        run_pipeline_graph("policy_fixture", profile, initial_state={}, start_node="finish",
                           print_results=False, write_snapshot=lambda *_: None)
    adapter.begin_loop.assert_not_called()
    assert not calls(tmp_path)


def test_stopped_director_loop_preserves_legacy_stop_record(tmp_path, monkeypatch):
    from core import application
    from core.graph import director
    monkeypatch.setattr(application, "dev_path", lambda *parts: tmp_path.joinpath(*parts))
    recommend = Mock(side_effect=AssertionError("Pipeline stopped; do not invoke director"))
    monkeypatch.setattr(director, "decide", recommend)
    graph = Mock(return_value={"pipeline_outcome": {"status": "stopped", "reason": "No plan"}})
    write = Mock()
    application.run_iterations("demo", {"director": {"enabled": True}},
                               seed={"research_direction": "check"}, start_node="plan_implementation",
                               run_mode="loop", campaign_state={}, run_graph=graph, reporter=Mock(),
                               write_snapshot=write, emit=Mock())
    graph.assert_called_once()
    recommend.assert_not_called()
    assert write.call_args.args[1] == "director"
    assert write.call_args.args[2]["director_decision"]["action"] == "stop"
