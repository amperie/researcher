"""Public-API-only extension author scenarios, executable without graph imports."""
import json
from pathlib import Path

import pytest


def provider(tmp_path, name="worker", **manifest_fields):
    (tmp_path/f"{name}.py").write_text('''import json,sys
q=json.load(sys.stdin)
if q['method']=='go':
    r={'count':q['params']['state'].get('count',0)+1,'_view':{'title':'Count'}}
else:r=q['params']
print(json.dumps({'api':'researcher/1','result':r}))''')
    path=tmp_path/f"{name}.json"
    path.write_text(json.dumps(dict(api="researcher/1",command=["{python}",f"{name}.py"], methods=["go","echo"],future={"x":1},**manifest_fields)))
    return path


def campaign(tmp_path, manifests):
    path=tmp_path/"campaign.json"
    path.write_text(json.dumps(dict(api="researcher/1",providers={str(i):p.name for i,p in enumerate(manifests)},steps=[dict(provider=str(i),method="go") for i in range(len(manifests))])))
    return path


def test_public_preflight_run_resume_inspect(tmp_path):
    from researcher import Plugin, run, inspect_campaign, inspect_journal, validate_provider, journal_steps
    a,b=provider(tmp_path,"a"),provider(tmp_path,"b")
    spec=campaign(tmp_path,[a,b]); db=tmp_path/"db.sqlite"
    info=inspect_campaign(spec,strict=True)
    assert len(info.providers)==2 and info.steps[0].method=="go"
    assert info.providers[0][1].supports("go") and not info.providers[0][1].supports("missing")
    assert validate_provider(a,required_methods=("echo",)).timeout==120
    assert not db.exists()
    assert Plugin(a).call("echo",answer=42)=={"answer":42}
    assert run(spec,db,limit=1)["count"]==1
    assert inspect_journal(db).completed_steps==1
    assert run(spec,db)["count"]==2
    status=inspect_journal(db)
    assert status.completed_steps==2 and status.state["count"]==2 and status.pending is None
    assert [i for i,_ in journal_steps(db)]==[1,2]


def test_diagnostics_and_opt_in_strictness(tmp_path):
    from researcher import ContractError, inspect_campaign, validate_provider, Plugin
    p=provider(tmp_path)
    with pytest.raises(ContractError,match="worker.json.*missing"):
        validate_provider(p,required_methods=("missing",))
    spec=campaign(tmp_path,[p]); data=json.loads(spec.read_text())
    data["steps"][0]["config"]="legacy payload";spec.write_text(json.dumps(data))
    assert inspect_campaign(spec).steps[0].method=="go"
    with pytest.raises(ContractError,match=r"steps\[0\]\.config"):
        inspect_campaign(spec,strict=True)
    data["steps"][0]["method"]="not_declared";spec.write_text(json.dumps(data))
    with pytest.raises(ContractError,match=r"steps\[0\].*not_declared"):
        inspect_campaign(spec)
    with pytest.raises(ContractError,match="Unknown method"):
        Plugin(p).call("bad")
    p.write_text('{"api":"researcher/1","command":["x"],"methods":["go"],"timeout":false}')
    with pytest.raises(ContractError,match="worker.json.*timeout"):
        validate_provider(p)


def test_strict_schema_and_result_parity(tmp_path):
    from researcher import schema, inspect_campaign, validate_provider, validate_experiment_result, ContractError
    import jsonschema
    p=provider(tmp_path,recovery_policy="reconclie")
    spec=campaign(tmp_path,[p])
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(json.loads(p.read_text()),schema("provider-v1"))
    with pytest.raises(ContractError,match="recovery_policy"):
        validate_provider(p)
    with pytest.raises(ContractError,match="recovery_policy"):
        inspect_campaign(spec,strict=True)
    assert inspect_campaign(spec).steps
    p=provider(tmp_path,recovery_policy="reconcile")
    jsonschema.validate(json.loads(p.read_text()),schema("provider-v1"))
    jsonschema.validate(json.loads(spec.read_text()),schema("campaign-v1"))
    assert inspect_campaign(spec,strict=True).providers[0][1].recovery_policy=="reconcile"
    valid={"experiment_id":"sample","proposal_name":"mean","metrics":{"loss":.25},"artifacts":{"report":"ref"}}
    jsonschema.validate(valid,schema("experiment-result-v1"))
    assert validate_experiment_result(valid)==valid
    for bad in ({**valid,"metrics":{"loss":float("nan")}}, {**valid,"metrics":{"loss":True}}, {**valid,"artifacts":[]}, {**valid,"experiment_id":""}):
        with pytest.raises(ContractError):validate_experiment_result(bad)
    with pytest.raises(ContractError,match="Unknown schema"):schema("../../bad")


def test_capability_introspection_and_missing_journal(tmp_path):
    from researcher import (describe_capabilities, require_capabilities, validate_provider, inspect_journal,
                            journal_steps, ContractError)
    from types import SimpleNamespace
    adapter=SimpleNamespace(prepare_experiment=lambda *_: {})
    assert not describe_capabilities(adapter)["prepare"]
    require_capabilities(adapter,"prepare")
    with pytest.raises(ContractError,match="execute_experiment"):require_capabilities(adapter,"execute")
    with pytest.raises(ContractError,match="Unknown capability"):require_capabilities(adapter,"unknown")
    assert validate_provider(provider(tmp_path),required_methods="go").supports("go")
    with pytest.raises(FileNotFoundError,match="Run a campaign"):inspect_journal(tmp_path/"missing.db")
    with pytest.raises(FileNotFoundError):list(journal_steps(tmp_path/"missing.db"))


def test_strict_hosts_and_journal_migration(tmp_path, monkeypatch):
    from researcher import inspect_campaign, inspect_journal, journal_steps, ContractError
    p=provider(tmp_path); spec=campaign(tmp_path,[p]); data=json.loads(spec.read_text());data["hosts"]="hosts.json";spec.write_text(json.dumps(data))
    hosts=tmp_path/"hosts.json"
    for invalid in ({"controller":{}},{"a":{}},{"a":{"cwd":"/tmp","ssh":"host"}}):
        hosts.write_text(json.dumps(invalid))
        with pytest.raises(ContractError,match="hosts"):inspect_campaign(spec,strict=True)
    hosts.write_text(json.dumps({"a":{"cwd":"/tmp","cpu":True}}))
    assert inspect_campaign(spec,strict=True).batch
    old=tmp_path/"old.db";old.touch()
    monkeypatch.setattr("researcher.storage.runtime_path",lambda _:tmp_path/"mapped.db")
    with pytest.raises(RuntimeError,match="pending migration"):inspect_journal(old)
    with pytest.raises(RuntimeError,match="pending migration"):list(journal_steps(old))
