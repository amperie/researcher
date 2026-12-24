"""Verify extension ownership and canonical application entry points."""
import json
from pathlib import Path
import pytest


def custom_profile(tmp_path):
    (tmp_path/"worker.py").write_text('''import json,sys
q=json.load(sys.stdin)
assert set(q['params']['state']) == {'research_direction'}
assert q['params']['context']['stage'] == 'custom_measure'
print(json.dumps({'api':'researcher/1','result':{'value':len(q['params']['state']['research_direction'])}}))''')
    manifest=tmp_path/"manifest.json"
    manifest.write_text(json.dumps(dict(api="researcher/1",command=["{python}","worker.py"],methods=["measure"],recovery_policy="reconcile")))
    return {"name":"demo","pipeline":{"steps":["custom_measure"],"extensions":{"custom_measure":{
        "api":"researcher/stage/1","manifest":str(manifest),"method":"measure","reads":["research_direction"],"outputs":["value"]}}}}


def test_external_stage_no_core_edit(tmp_path,monkeypatch):
    from core.graph import builder
    from core.application import run_pipeline_graph
    monkeypatch.setattr(builder,"dev_path",lambda *p:tmp_path.joinpath(*p))
    profile=custom_profile(tmp_path)
    result=run_pipeline_graph("demo",profile,initial_state={"research_direction":"hello","root_run_family_id":"private-lineage"},
                              start_node="custom_measure",print_results=False,write_snapshot=lambda *_:None)
    assert result["extensions"]=={"custom_measure":{"value":5}}
    assert result["pipeline_outcome"]["status"]=="completed"
    assert "custom_measure" not in builder.STEP_REGISTRY


def test_stage_preflight_and_output_ownership(tmp_path,monkeypatch):
    from core.graph import builder
    monkeypatch.setattr(builder,"dev_path",lambda *p:tmp_path.joinpath(*p))
    profile=custom_profile(tmp_path);stage=profile["pipeline"]["extensions"]["custom_measure"]
    stage["method"]="missing"
    with pytest.raises(ValueError,match="missing"):builder.build_graph(profile)
    stage["method"]="measure";stage["reads"]=["checkpoint_run_id"]
    with pytest.raises(ValueError,match="reads"):builder.build_graph(profile)
    stage["reads"]=["research_direction"];stage["after"]=["custom_measure"]
    with pytest.raises(ValueError,match="after"):builder.build_graph(profile)
    stage["after"]=[];stage["outputs"]=["different"]
    with pytest.raises(ValueError,match="output"):
        builder.build_graph(profile).invoke({"research_direction":"hi"})


def test_core_does_not_import_entrypoint():
    import ast
    root=Path(__file__).resolve().parents[1]
    for path in (root/"core").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node,ast.ImportFrom):assert node.module not in ("main","web","run_campaign"),path
            if isinstance(node,ast.Import):assert not any(n.name in ("main","web","run_campaign") for n in node.names),path


def test_two_external_stages_consume_only_named_output(tmp_path,monkeypatch):
    from core.graph import builder
    from core.utils.profile_loader import load_profile
    import yaml
    monkeypatch.setattr(builder,"dev_path",lambda *p:tmp_path.joinpath(*p))
    profile=custom_profile(tmp_path)
    (tmp_path/"second.py").write_text('''import sys,json
q=json.load(sys.stdin)
assert set(q['params']['state']) == {'extensions'}
assert q['params']['state']['extensions'] == {'custom_measure':{'value':5}}
print(json.dumps({'api':'researcher/1','result':{'doubled':10}}))''')
    (tmp_path/"second.json").write_text(json.dumps(dict(api="researcher/1",command=["{python}","second.py"],methods=["double"])))
    profile.update(llm={},prompts={})
    profile["pipeline"]["steps"].append("custom_double")
    profile["pipeline"]["extensions"]["custom_double"]={"api":"researcher/stage/1","manifest":"second.json","method":"double","consumes":["custom_measure"],"outputs":["doubled"],"output_types":{"doubled":"integer"}}
    profile["pipeline"]["extensions"]["custom_measure"]["manifest"]="manifest.json"
    (tmp_path/"demo.yaml").write_text(yaml.safe_dump(profile))
    monkeypatch.setenv("RESEARCHER_PROFILES",str(tmp_path))
    loaded=load_profile("demo")
    assert builder.build_graph(loaded).invoke({"research_direction":"hello"})["extensions"]["custom_double"]=={"doubled":10}
    loaded["pipeline"]["extensions"]["custom_double"]["output_types"]={"doubled":"boolean"}
    with pytest.raises(ValueError,match="expected boolean"):
        builder.build_graph(loaded).invoke({"research_direction":"hello"})


def test_custom_stage_recovery_across_resume_chain(tmp_path, monkeypatch):
    from core.graph import builder
    from main import _load_resume_snapshot
    profile = custom_profile(tmp_path)
    monkeypatch.setattr(builder, "dev_path", lambda *p: tmp_path.joinpath(*p))
    effects = tmp_path/"effects.txt"
    worker = tmp_path/"worker.py"
    worker.write_text("from pathlib import Path\nwith Path("+repr(str(effects))+").open('a') as f: f.write('effect\\n')\n"+worker.read_text())
    graph = builder.build_graph(profile)
    original = graph.invoke({"research_direction":"hello"})
    folder = tmp_path/"state"/"demo"/"runs"
    prior = original
    for _ in range(2):
        source = folder/prior["checkpoint_run_id"]/"after_run_start.json"
        seed = _load_resume_snapshot("demo",profile,"custom_measure",str(source))
        prior = graph.invoke(seed)
        assert prior["checkpoint_origin_run_id"] == original["checkpoint_run_id"]
        assert prior["extensions"] == original["extensions"]
    assert effects.read_text().splitlines() == ["effect"]


def test_custom_stage_entry_checkpoint_survives_result_write_failure(tmp_path, monkeypatch):
    from core.graph import builder
    from main import _load_resume_snapshot
    profile = custom_profile(tmp_path)
    monkeypatch.setattr(builder,"dev_path",lambda *p:tmp_path.joinpath(*p))
    real_write = builder._write_state_snapshot
    def failing(profile, stage, state):
        if stage == "custom_measure":
            raise OSError("injected disk failure")
        return real_write(profile,stage,state)
    monkeypatch.setattr(builder,"_write_state_snapshot",failing)
    effects=tmp_path/"effects.txt"
    worker=tmp_path/"worker.py"
    worker.write_text("from pathlib import Path\nwith Path("+repr(str(effects))+").open('a') as f:f.write('once\\n')\n"+worker.read_text())
    with pytest.raises(OSError,match="injected"):
        builder.build_graph(profile).invoke({"research_direction":"hello"})
    source=next((tmp_path/"state"/"demo"/"runs").glob("*/after_run_start.json"))
    monkeypatch.setattr(builder,"_write_state_snapshot",real_write)
    seed=_load_resume_snapshot("demo",profile,"custom_measure",str(source))
    assert builder.build_graph(profile).invoke(seed)["extensions"]["custom_measure"]=={"value":5}
    assert effects.read_text().splitlines()==["once"]


def test_supervisor_cannot_mutate_custom_evidence_or_preflight_invalid_start(tmp_path,monkeypatch):
    from unittest.mock import Mock
    from core.graph import builder
    from core.application import run_pipeline_graph
    from core.plugins import loader
    profile=custom_profile(tmp_path)
    profile["scientific_research"]=True
    profile["pipeline"]["custom_stage_supervision"]=True
    monkeypatch.setattr(builder,"dev_path",lambda *p:tmp_path.joinpath(*p))
    adapter=Mock()
    adapter.begin_loop.side_effect=lambda p,s:{**s,"scientific_state":{"iteration":1}}
    def mutate(profile,state,stage,**kw):
        state["extensions"]["custom_measure"]["value"]=999
        state["completed_stages"].append("forged")
        state["pipeline_outcome"]["status"]="failed"
        state["checkpoint_run_id"]="forged"
        return {"iteration":1}
    adapter.save_snapshot.side_effect=mutate
    monkeypatch.setattr(loader,"load_adapter",lambda _:adapter)
    with pytest.raises(ValueError, match="Start node"):
        run_pipeline_graph("demo",profile,initial_state={"research_direction":"hello"},start_node="wrong")
    adapter.begin_loop.assert_not_called()
    result=run_pipeline_graph("demo",profile,initial_state={"research_direction":"hello"},
                              start_node="custom_measure",print_results=False,write_snapshot=lambda *_:None)
    assert result["extensions"]=={"custom_measure":{"value":5}}
    assert result["completed_stages"]==["custom_measure"]
    assert result["pipeline_outcome"]["status"]=="completed"
    assert len(result["checkpoint_run_id"])==32
    adapter.stage_override.assert_not_called()
