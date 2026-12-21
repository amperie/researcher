import json
from core.utils.profile_loader import list_profiles, load_profile
from core.graph.builder import build_graph


def test_external_graph(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCHER_PROFILES",str(tmp_path))
    monkeypatch.setattr("core.graph.builder.dev_path",lambda *p:tmp_path.joinpath(*p))
    (tmp_path/"external.yaml").write_text("""
name: external
pipeline:
  steps: [prepare_experiment, execute_experiment]
storage: {local_results_dir: tmp}
experiment_adapter: {manifest: tool.json}
llm: {}
prompts: {}
""")
    (tmp_path/"tool.json").write_text(json.dumps(dict(api="researcher/1",command=["{python}","tool.py"],
        methods=["prepare_experiment","execute_experiment"])))
    (tmp_path/"tool.py").write_text("""
import sys,json
q=json.load(sys.stdin)
p,s=q['params']['args']
if q['method']=='prepare_experiment':
    out=dict(experiment_artifacts=[dict(score=8)])
else:
    out=dict(experiment_results=s['experiment_artifacts'])
print(json.dumps(dict(api=q['api'],result=out)))
""")
    assert "external" in list_profiles()
    graph=build_graph(load_profile("external"))
    result=graph.invoke({"profile_name":"external","errors":[]})
    assert result["experiment_results"]==[{"score":8}] and not result["errors"]
