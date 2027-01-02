"""Public extension authoring contracts; exercises actual independent subprocesses."""
import ast
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from researcher import (
    ContractError, Plugin, ProviderOutputError, inspect_journal, run, schema,
    validate_experiment_result, validate_presentation, validate_view,
)
from researcher.presentation import legacy_view

ROOT = Path(__file__).resolve().parents[1]


def write(path, content):
    path.write_text(json.dumps(content), encoding="utf-8")
    return path


def command(*args):
    return subprocess.run([sys.executable, "-S", "-m", "researcher.contract_cli", *map(str,args)],
                          cwd=ROOT, capture_output=True, text=True)


def bundle(tmp_path, view, *, opt_in=True):
    (tmp_path/"worker.py").write_text(
        'import json,sys,pathlib\n'
        'req=json.load(sys.stdin)\n'
        'p=pathlib.Path("effects"); p.write_text(p.read_text()+"x" if p.exists() else "x")\n'
        'print(json.dumps({"api":"researcher/1","result":{"score":2,"_view":'+repr(view)+'}}))\n')
    spec = {"api":"researcher/1","command":["{python}","worker.py"],"methods":["measure"]}
    if opt_in:
        spec["view_contract"]="researcher/view/1"
    manifest = write(tmp_path/"provider.json", spec)
    campaign = write(tmp_path/"campaign.json", {"api":"researcher/1",
        "providers":{"p":manifest.name},"steps":[{"provider":"p","method":"measure"}]})
    return manifest, campaign, tmp_path/"journal.db"


GOOD={"title":"Held-out accuracy","metrics":{"correct":2},"total":3,
      "presentation":{"phase":"evaluate","columns":{"correct":{"label":"Correct","series":"heldout"}}},
      "files":[{"name":"correct","kind":"predictions","value":[{"id":1,"question":"2+2","expected":"4","generated":"4","correct":True}]}]}


def test_view_schema_and_runtime():
    from jsonschema import Draft202012Validator
    from researcher.contracts import SCHEMA_NAMES
    assert set(SCHEMA_NAMES) == {p.stem for p in (ROOT/"researcher/schemas").glob("*.json")}
    for name in SCHEMA_NAMES:
        Draft202012Validator.check_schema(schema(name))
    Draft202012Validator(schema("view-v1")).validate(GOOD)
    assert validate_view(GOOD) is GOOD
    assert validate_presentation({"trend":False}) == {"trend":False}
    for value in ({}, {"metrics":{"fraction":.5},"presentation":{"format":"ratio"}},
                  {"files":[{"name":"artifact","handle":"id-3.json"}]}):
        Draft202012Validator(schema("view-v1")).validate(value)
        assert validate_view(value) is value


@pytest.mark.parametrize("view",[
    [], {"title":""}, {"summary":22}, {"metrics":{"a":True}},
    {"metrics":{"a":float("nan")}}, {"metrics":{"a":10**500}},
    {"metrics":{"a":-1},"total":2}, {"metrics":{"a":3},"total":2},
    {"total":0}, {"total":2,"presentation":{"format":"ratio"}},
    {"metrics":{"a":2},"presentation":{"format":"ratio"}},
    {"presentation":{"phase":"custom"}}, {"presentation":{"format":"percent"}},
    {"presentation":{"trend":"yes"}}, {"presentation":{"columns":[]}},
    {"presentation":{"columns":{"a":{"label":"Missing metric"}}}},
    {"metrics":{"a":1,"b":2},"presentation":{"columns":{"a":{"series":"b"}}}},
    {"files":[{"name":"x","handle":"../path"}]}, {"files":[{"name":"x","handle":".."}]}, {"files":[{"name":"x","handle":"."}]}, {"files":[{"name":"x","value":1,"handle":"h"}]},
    {"files":[{"name":"x"}]}, {"files":[{"name":"x","value":1},{"name":"x","value":2}]},
    {"files":[{"name":"x","kind":"unknown","value":[]}]},
    {"files":[{"name":"x","kind":"predictions","value":{}}]},
    {"files":[{"name":"x","kind":"predictions","value":[{"id":1,"correct":"yes"}]}]},
    {"files":[{"name":"x","value":"x"*132000}]},
    {"files":[{"name":str(i),"value":"x"*100000} for i in range(3)]},
    {"files":[{"name":"x","value":float("inf")}]},
    {"files":[{"name":"x","value":"\ud800"}]},
    {"custom_html":"<div>ignored</div>"},
])
def test_invalid_views_fail_explicitly(view):
    with pytest.raises(ContractError):
        validate_view(view)


def test_strict_provider_effect_is_not_replayed(tmp_path):
    manifest, campaign, journal=bundle(tmp_path,{"metrics":{"score":"invalid"}})
    with pytest.raises(ProviderOutputError,match="metrics.score"):
        run(campaign,journal)
    info=inspect_journal(journal)
    assert info.completed_steps==0 and info.pending["step"]==1
    assert (tmp_path/"effects").read_text()=="x"
    from researcher import CampaignBusy, CampaignRecoveryRequired
    # Inspect rather than wait on an unexpired reservation; explicit replay is
    # disallowed before expiry without an operator acknowledging the outcome.
    from researcher import CampaignJournal
    with pytest.raises((ValueError,RuntimeError)):
        CampaignJournal(journal).allow_replay(1,info.pending["campaign"])
    assert (tmp_path/"effects").read_text()=="x"


def test_legacy_view_remains_raw_and_can_resume(tmp_path):
    _,campaign,journal=bundle(tmp_path,["legacy"],opt_in=False)
    assert run(campaign,journal)["_view"]==["legacy"]
    assert run(campaign,journal)["_view"]==["legacy"]
    assert (tmp_path/"effects").read_text()=="x"
    assert legacy_view(["legacy"])=={}
    old={"title":"Old","metrics":{"a":1},"files":[{"name":"legacy","file":"pred.json","size":1}],"unknown":7}
    assert legacy_view(old)==old
    assert legacy_view({"metrics":[],"files":[None],"presentation":{"columns":[]}})=={"files":[],"presentation":{"columns":{}}}


def test_contract_cli_read_only_and_independent(tmp_path):
    manifest,campaign,journal=bundle(tmp_path,GOOD)
    listed=command("schema")
    assert listed.returncode==0 and "view-v1" in json.loads(listed.stdout)["schemas"]
    assert json.loads(command("schema","provider-v1").stdout)["properties"]["view_contract"]["const"]=="researcher/view/1"
    assert command("schema","missing").returncode==2
    pre=command("provider",manifest,"--require","measure")
    assert pre.returncode==0 and json.loads(pre.stdout)["manifest"]["methods"]==["measure"]
    assert command("provider",manifest,"--require","unknown").returncode==2
    assert command("provider",manifest,"--capability","queue").returncode==2
    assert command("campaign",campaign).returncode==0
    assert command("view",write(tmp_path/"view.json",GOOD)).returncode==0
    assert command("view",write(tmp_path/"bad.json",[])).returncode==2
    assert command("view",write(tmp_path/"hints.json",{"trend":True}),"--presentation-only").returncode==0
    assert command("journal",journal).returncode==2
    assert not journal.exists() and not (tmp_path/"effects").exists()
    assert run(campaign,journal)["score"]==2
    before=journal.read_bytes()
    info=json.loads(command("journal",journal,"--reproducibility").stdout)
    assert info["completed_steps"]==1 and info["reproducibility"] and "state" not in info
    assert json.loads(command("journal",journal,"--state").stdout)["state"]["score"]==2
    assert journal.read_bytes()==before
    spec=json.loads(manifest.read_text());spec["view_contract"]="unsupported";write(manifest,spec)
    assert command("provider",manifest).returncode==2
    with pytest.raises(ContractError,match="view_contract"):
        Plugin(manifest)


def test_large_scientific_int_validation_does_not_overflow():
    assert validate_experiment_result({"experiment_id":"e","proposal_name":"p","metrics":{"large":10**500}})["metrics"]["large"]==10**500


def test_public_sdk_does_not_import_optional_implementation():
    for path in [*(ROOT/"researcher").rglob("*.py"), *(ROOT/"examples/extensions").rglob("*.py")]:
        for node in ast.walk(ast.parse(path.read_text())):
            names = [n.name for n in node.names] if isinstance(node,ast.Import) else [node.module] if isinstance(node,ast.ImportFrom) and node.level==0 else []
            assert not any(name and name.split(".")[0] in {"core","web","navigator","langgraph"} for name in names), path


def test_outer_view_methods_fail_controlled_and_legacy_projection_is_supported():
    from researcher.presentation import validate_reply
    for invalid in ([], 1, {"title":"X","profile":"P"}, {"title":"X","profile":"P","projection":"unknown"}):
        with pytest.raises(ProviderOutputError):
            validate_reply("explorer.detail",invalid)
    with pytest.raises(ProviderOutputError):
        validate_reply("execution.result",[])
    view={**GOOD,"profile":"Test profile"}
    assert validate_reply("measure",{"_view":view})["_view"]==view
    history={"title":"Test","profile":"P","projection":"history","snapshots":[{"state":{},"writes":[],"stage":"research","date":"2026-01-01"}]}
    assert validate_reply("explorer.detail",history)==history
    job={"id":"1","stage":"score","host":"local","state":"succeeded","stages":["score"],"results":{"score":GOOD},"request":{"task":"test","request_id":"1"}}
    execution={"title":"Trial","profile":"P","projection":"execution","job":job,"events":[]}
    assert validate_reply("explorer.detail",execution)==execution
    direct={"title":"Trial","profile":"P","loops":[{"title":"Loop","steps":[{**GOOD,"stage":"evaluate","status":"succeeded"}]}]}
    assert validate_reply("explorer.detail",direct)==direct


def test_legacy_bad_explorer_detail_returns_controlled_error(monkeypatch):
    from fastapi import HTTPException
    from web import progress
    class Broken:
        def call(self, method, **params):
            return []
    monkeypatch.setattr(progress,"extensions",lambda:[("broken",Broken())])
    with pytest.raises(HTTPException) as exc:
        progress.detail("broken~run")
    assert exc.value.status_code == 404


@pytest.mark.parametrize("reply",["not json", "[]", '{"api":"wrong","result":{}}', '{"api":"researcher/1","result":NaN}'])
def test_opted_in_malformed_success_response_fences_reservation(tmp_path,reply):
    manifest,campaign,journal=bundle(tmp_path,GOOD)
    (tmp_path/"worker.py").write_text('from pathlib import Path\nPath("effects").write_text("x")\nprint('+repr(reply)+')\n')
    with pytest.raises(ProviderOutputError):
        run(campaign,journal)
    assert inspect_journal(journal).pending is not None
    assert (tmp_path/"effects").read_text()=="x"


def test_column_file_alias_and_manifest_inspection(tmp_path):
    value={"metrics":{"correct":1},"presentation":{"columns":{"correct":{"file":"rows"}}},"files":[{"name":"rows","value":[]}]}
    assert validate_view(value)==value
    with pytest.raises(ContractError,match="matching artifact"):
        validate_view({**value,"files":[]})
    manifest,_,_=bundle(tmp_path,GOOD)
    result=json.loads(command("provider",manifest).stdout)
    assert result["manifest"]["view_contract"]=="researcher/view/1"


@pytest.mark.parametrize("reply",["["*10000 + "0" + "]"*10000, "9"*5000])
def test_opted_in_parser_limits_do_not_reopen_effect(tmp_path,reply):
    _,campaign,journal=bundle(tmp_path,GOOD)
    (tmp_path/"worker.py").write_text('from pathlib import Path\nPath("effects").write_text("x")\nprint('+repr(reply)+')\n')
    with pytest.raises(ProviderOutputError):
        run(campaign,journal)
    assert inspect_journal(journal).pending is not None


def test_unreadable_journal_does_not_hide_other_campaigns(tmp_path,monkeypatch):
    from fastapi import HTTPException
    from web import progress
    _,campaign,journal=bundle(tmp_path,GOOD)
    run(campaign,journal)
    broken=tmp_path/"broken.db"
    broken.write_bytes(b"not a database")
    monkeypatch.setenv("RESEARCHER_JOURNALS",str(tmp_path))
    monkeypatch.setattr(progress,"extensions",lambda:[])
    monkeypatch.setattr(progress,"history",lambda _, *, summary=False: {})
    monkeypatch.setattr(progress,"execution_queue",lambda:None)
    listing=progress.runs()
    assert any(row["id"]=="journal-journal" for row in listing["runs"])
    assert "Journal broken unavailable" in listing["alerts"]
    assert not any(row["id"]=="journal-broken" for row in listing["runs"])
    # The underlying evidence is never repaired or overwritten by the reader.
    with pytest.raises(HTTPException) as exc:
        progress.detail("journal-broken")
    assert exc.value.status_code==404
    assert broken.read_bytes()==b"not a database"


def test_invalid_primary_explorer_does_not_hide_healthy_provider(tmp_path,monkeypatch):
    from web import progress
    good=tmp_path/"provider.json"
    write(good,{"api":"researcher/1","command":["{python}","worker.py"],"methods":["explorer.runs"]})
    (tmp_path/"worker.py").write_text(
        'import json,sys\njson.load(sys.stdin)\nprint(json.dumps({"api":"researcher/1","result":{"runs":[{"id":"r","title":"Good","profile":"P","status":"recorded","last":"2026-01-01","kind":"Campaign"}]}}))\n')
    monkeypatch.setenv("RESEARCHER_PRIMARY_EXPLORER",str(tmp_path/"missing.json"))
    monkeypatch.setenv("RESEARCHER_EXPLORERS",str(good))
    monkeypatch.setattr(progress,"execution_queue",lambda:None)
    listing=progress.runs(live=True)
    assert [r["id"] for r in listing["runs"]]==["provider0~r"]
    assert listing["alerts"]==["Primary provider unavailable"]
