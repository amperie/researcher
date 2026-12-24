"""Read-only scoped host API, with real researcher/1 subprocess fixtures."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from navigator.app import create_app
from web import progress, service
from web.app import app


API = "/api/presentation/v1"
KEY = "journal-shared"

# Subprocess writes only a disposable test call log; no execution or LLM.
PROVIDER = r'''
import json, pathlib, sys, time
r=json.load(sys.stdin)
root=pathlib.Path(__file__).parent
d=json.loads((root/"data.json").read_text())
with (root/"calls.jsonl").open("a") as f:
    f.write(json.dumps(r)+"\n")
method=r["method"]
p=r["params"]
if method=="explorer.runs":
    out={"runs":[{"id":d["key"],"title":d["title"],"profile":"synthetic","status":"recorded","last":"2026-01-01","kind":"Trial","trials":[{"id":"sub","loop":0,"step":0,"title":"Trial child"}]}],"alerts":[]}
    if d.get("malformed_child_collection"):
        out["runs"].insert(0,{"id":"bad-collection","title":"Malformed unrelated row","kind":"Trial","trials":42})
    if d.get("ambiguous"):
        out["runs"].append({"id":"sub","title":"Duplicate child","profile":"synthetic","status":"recorded","last":"2026-01-01","kind":"Trial"})
    if d.get("truncated_listing"):
        out["next_cursor"]="not-complete"
elif method=="explorer.detail":
    if d.get("detail_missing"):
        print(json.dumps({"api":"researcher/1","error":"not found"}))
        sys.exit(0)
    out={"id":p["key"],"title":d["title"]+" legacy","profile":"synthetic","loops":[
      {"title":"L","steps":[{"title":"Measured","stage":"evaluate","status":"recorded",
        "metrics":{"count":0},"files":[{"name":"Inline","value":{"source":d["title"],"value":0}},
        {"name":"Provider file","handle":"legacy-file"}, {"name":"Unresolved","file":"path.json","phase":"main","size":"10"}]}]}]}
elif method=="explorer.presentation":
    if d.get("native_timeout"):
        time.sleep(2.0)
    out={"api":d.get("api","researcher.presentation/1"),"resource":{"kind":"trial","id":d.get("native_id",p["key"]),"revision":"r1"},
        "view":p["view"],"title":d["title"]+" native","state":"ready","models":[
           {"id":"finding","type":"finding","text":"Stored synthetic result","status":"observed","evidence_refs":["file"]},
           {"id":"artifacts","type":"artifact_list","items":[{"ref":"file","label":"Measured file","kind":"table","handle":d.get("handle","native-file")}]},
           {"id":"hidden-artifacts","type":"artifact_list","items":[{"ref":"hidden","label":"Hidden file","kind":"table","handle":"hidden-file"}]}],
        "sections":[{"id":"result","intent":"understand_finding","model_ref":"finding","priority":"primary","disclosure":"default"},
            {"id":"files","intent":"inspect_artifacts","model_ref":"artifacts","priority":"context","disclosure":"default"}],
        "actions":[]}
    if d.get("bad_section"):
        out["sections"].append({"id":"bad","intent":"not-a-known-intent","model_ref":"hidden-artifacts","priority":"context","disclosure":"default"})
    if d.get("inert_diagnostic"):
        out["models"].append({"id":"diag","type":"diagnostics","items":[{"label":"Inert value","value":{"evidence_refs":["hidden"]}}]})
        out["sections"].append({"id":"diag-section","intent":"inspect_diagnostics","model_ref":"diag","priority":"diagnostic","disclosure":"default"})
    if d.get("resource_links"):
        out["models"].append({"id":"related","type":"resource_list","items":[
            {"ref":p["key"],"label":"Same resource","kind":"trial"},
            {"ref":"sub","label":"Known child","kind":"trial"},
            {"ref":"foreign","label":"Not in listing","kind":"record"}]})
        out["sections"].append({"id":"related-sec","intent":"browse_resources","model_ref":"related","priority":"context","disclosure":"default"})
    if d.get("write_action"):
        out["actions"].append({"id":"scan","kind":"scan_orphans","label":"Scan","resource_ref":p["key"],"availability":"available","confirmation":True})
elif method=="explorer.artifact":
    out={"provider":d["title"],"key":p["key"],"handle":p["handle"]}
else:
    raise RuntimeError("Unexpected provider call")
print(json.dumps({"api":"researcher/1","result":out}))
'''


def fixture_provider(root: Path, title, *, key=KEY, versions=("researcher.presentation/1",), native=True, artifact=True, timeout=4, **fields):
    root.mkdir()
    (root/"provider.py").write_text(PROVIDER)
    (root/"data.json").write_text(json.dumps({"title":title,"key":key,**fields}))
    methods=["explorer.runs","explorer.detail"]
    if native:
        methods.append("explorer.presentation")
    if artifact:
        methods.append("explorer.artifact")
    manifest={"api":"researcher/1","command":["{python}","provider.py"],"methods":methods,"timeout":timeout}
    if versions is not None:
        manifest["presentation_versions"]=list(versions)
    path=root/"provider.json"
    path.write_text(json.dumps(manifest))
    return path


def update(path, **kw):
    data=path.parent/"data.json"
    data.write_text(json.dumps({**json.loads(data.read_text()),**kw}))


def calls(path):
    log=path.parent/"calls.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def configure(monkeypatch,tmp_path,primary=None,secondary=None):
    monkeypatch.setattr(progress,"ROOT",tmp_path)
    monkeypatch.setattr(progress,"execution_queue",lambda:None)
    monkeypatch.setenv("RESEARCHER_JOURNALS",str(tmp_path))
    if primary:
        monkeypatch.setenv("RESEARCHER_PRIMARY_EXPLORER",str(primary))
    else:
        monkeypatch.delenv("RESEARCHER_PRIMARY_EXPLORER",raising=False)
    if secondary:
        monkeypatch.setenv("RESEARCHER_EXPLORERS",str(secondary))
    else:
        monkeypatch.delenv("RESEARCHER_EXPLORERS",raising=False)


def journal(path):
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE evidence(step INTEGER PRIMARY KEY,campaign TEXT,state TEXT)")
        db.execute("INSERT INTO evidence VALUES(?,?,?)",(1,"local",json.dumps({"_view":{
            "title":"Local measurement","profile":"synthetic","metrics":{"count":1},"files":[{"name":"Local inline","value":{"local":True}}]}})))
    return path.read_bytes()


def request_scope(namespace="",**kwargs):
    return {"source":"provider","namespace":namespace,"key":KEY,**kwargs}


def read(c, params):
    r=c.get(API+"/resource",params=params)
    assert r.status_code==200, r.text
    return r.json()


def preview(c,params,result,ref):
    return c.get(API+"/artifact",params={**params,"revision":result["revision"],"ref":ref})


def ref_for(result,label):
    return next(
        i["ref"] for m in result["presentation"]["models"]
        if m["type"] in ("artifact_list","evidence_list") for i in m["items"]
        if i["label"]==label
    )


def test_scope_collision_real_wire_and_unchanged_local_journal(tmp_path,monkeypatch):
    a=fixture_provider(tmp_path/"a","Primary")
    b=fixture_provider(tmp_path/"b","Secondary")
    configure(monkeypatch,tmp_path,a,b)
    jp=tmp_path/"shared.db"
    before=journal(jp)
    with TestClient(app) as c:
        legacy=c.get("/workspace/runs/"+KEY).json()
        assert legacy["loops"][0]["steps"][0]["title"]=="Local measurement"
        listed=c.get(API+"/resources",params={"source":"workspace"}).json()["runs"]
        assert {(row["source"],row["namespace"],row["key"]) for row in listed}=={
            ("journal","",KEY),("provider","",KEY),("provider","provider0",KEY)}
        assert len({row["id"] for row in listed})==3
        assert {row["legacy_id"] for row in listed}=={KEY,"provider0~"+KEY}
        provider=next(row for row in listed if row["source"]=="provider" and row["namespace"]=="provider0")
        assert provider["trials"][0]["parent"]==provider["id"]
        assert provider["trials"][0]["key"]==KEY
        first=read(c,request_scope())
        second=read(c,request_scope("provider0"))
        local=read(c,{"source":"journal","key":KEY})
        assert first["presentation"]["title"]=="Primary native"
        assert second["presentation"]["title"]=="Secondary native"
        assert first["scope"]["id"]!=second["scope"]["id"]!=local["scope"]["id"]
        assert local["presentation"]["resource"]["kind"]=="campaign"
        assert first["original_evidence_available"] and not first["fallback"]
        assert c.get(API+"/original",params=request_scope()).json()["detail"]["title"]=="Primary legacy"
        assert preview(c,request_scope(),first,"file").json()=={"provider":"Primary","key":KEY,"handle":"native-file"}
        assert preview(c,request_scope("provider0"),second,"file").json()["provider"]=="Secondary"
        # Revision, ref and source must agree. Ref ids need not be globally unique.
        assert preview(c,request_scope("provider0"),first,"file").status_code==409
        assert preview(c,request_scope(),first,"native-file").status_code==404
        assert preview(c,request_scope(),first,"hidden").status_code==404
        legacy_stage=read(c,request_scope(loop=0,step=0))
        assert legacy_stage["fallback"] and not legacy_stage["native_attempted"]
        assert any(link["scope"]["id"]==legacy_stage["scope"]["id"] and link["step"]==0 for link in legacy_stage["links"])
        assert preview(c,request_scope(loop=0,step=0),legacy_stage,ref_for(legacy_stage,"Inline")).json()=={"source":"Primary","value":0}
        assert preview(c,request_scope(loop=0,step=0),legacy_stage,ref_for(legacy_stage,"Provider file")).json()["handle"]=="legacy-file"
        assert c.get(API+"/resource",params=request_scope(loop=2,step=0)).status_code==404
        assert c.get(API+"/resource",params={**request_scope("provider99")}).status_code==404
        assert c.get(API+"/resource",params={"source":"provider","key":"../x"}).status_code==422
    assert jp.read_bytes()==before
    assert all(r["params"]=={"key":KEY,"view":"overview"} for r in calls(a)+calls(b) if r["method"]=="explorer.presentation")
    assert not any(r["params"].get("handle")=="hidden-file" for r in calls(a)+calls(b))


def test_native_partial_identity_fallback_stale_and_read_only_actions(tmp_path,monkeypatch):
    a=fixture_provider(tmp_path/"a","Primary",bad_section=True,write_action=True,inert_diagnostic=True)
    configure(monkeypatch,tmp_path,a)
    with TestClient(app) as c:
        first=read(c,request_scope())
        assert not first["fallback"] and first["presentation"]["state"]=="partial"
        assert first["unavailable_sections"]
        assert preview(c,request_scope(),first,"hidden").status_code==404
        assert first["presentation"]["actions"]
        for action in first["presentation"]["actions"]:
            assert action["availability"]=="disabled"
        update(a,handle="new-file")
        # Even if provider incorrectly reuses native revision r1, old reference
        # cannot silently resolve to changed artifact content/handle.
        assert preview(c,request_scope(),first,"file").status_code==409
        updated=read(c,request_scope())
        assert preview(c,request_scope(),updated,"file").json()["handle"]=="new-file"
        update(a,native_id="foreign")
        fallback=read(c,request_scope())
        assert fallback["fallback"] and fallback["native_attempted"] and fallback["issues"]
        assert fallback["presentation"]["resource"]["id"]==KEY
        assert fallback["presentation"]["title"]=="Primary legacy"
        update(a,native_id=KEY,detail_missing=True)
        native_only=read(c,request_scope())
        assert not native_only["original_evidence_available"] and not native_only["fallback"]
        assert c.get(API+"/original",params=request_scope()).status_code==404


def test_legacy_no_capability_and_unknown_version_do_not_call_native(tmp_path,monkeypatch):
    a=fixture_provider(tmp_path/"legacy","Legacy",versions=None,native=False)
    b=fixture_provider(tmp_path/"future","Future",versions=("researcher.presentation/9",))
    configure(monkeypatch,tmp_path,a,b)
    with TestClient(app) as c:
        for namespace,path in (("",a),("provider0",b)):
            r=read(c,request_scope(namespace))
            assert r["fallback"] and not r["native_attempted"]
            assert preview(c,request_scope(namespace),r,ref_for(r,"Provider file")).status_code==200
            assert not any(x["method"]=="explorer.presentation" for x in calls(path))


def test_native_timeout_falls_back_exact_scope(tmp_path,monkeypatch):
    a=fixture_provider(tmp_path/"slow","Slow",timeout=1,native_timeout=True)
    configure(monkeypatch,tmp_path,a)
    with TestClient(app) as c:
        r=read(c,request_scope())
        assert r["fallback"] and r["native_attempted"]
        assert any("timed out" in x["message"] for x in r["issues"])


def test_custom_archive_and_record_tuple_legacy_routes(tmp_path,monkeypatch):
    archive={"id":"x","title":"Archive fixture","profile":"synthetic","loops":[{"title":"L",
             "steps":[{"title":"Review","stage":"review","status":"recorded","source":"archive","date":"","summary":"Recorded","groups":{}}]}]}
    def never_model(*args):
        raise AssertionError("presentation must never call Ask")
    with TestClient(create_app(lambda: ({"x":archive}, []),answer=never_model)) as c:
        r=read(c,{"source":"archive","key":"x"})
        assert r["scope"]["source"]=="archive"
        assert c.get("/runs/x").json()==archive
        assert c.get(API+"/resources",params={"source":"archive"}).json()["runs"][0]["key"]=="x"
        assert c.get(API+"/original",params={"source":"record","profile":"p","key":"x"}).status_code==404
    def bundle(profile_name,record_id):
        return {"profile_name":profile_name,"run":{"summary":{"record_id":record_id,"proposal_name":profile_name},
                "text_panels":[{"title":"Reason","body":"A retained detail"}]},
                "backend":{"mongo":{"artifacts":[]}}}
    monkeypatch.setattr(service,"get_run_bundle",bundle)
    with TestClient(app) as c:
        p=read(c,{"source":"record","profile":"p-one","key":"x"})
        q=read(c,{"source":"record","profile":"p","key":"one-x"})
        assert p["scope"]["legacy_id"]==q["scope"]["legacy_id"]
        assert p["scope"]["id"]!=q["scope"]["id"]
        assert p["selection"]["kind"]=="record_sections"
        assert p["selection"]["loops"][0]["steps"][0]["title"]=="Reason"
        r=read(c,{"source":"record","profile":"p-one","key":"x","loop":0,"step":0})
        assert r["selection"]["explicit"]
        assert c.get(API+"/original",params={"source":"record","profile":"p-one","key":"x"}).json()["detail"]["profile_name"]=="p-one"


def test_queue_and_history_primary_collision_with_real_readers(tmp_path,monkeypatch):
    from core.graph.history import record
    from researcher.execution.queue import Queue
    from researcher.execution.sdk import Submit
    queue_reader=progress.execution_queue
    qdir=tmp_path/"queue"; qdir.mkdir()
    (qdir/"config.json").write_text("{}")
    queue=Queue(qdir/"queue.db")
    job=queue.submit(Submit(task="sample",request_id="isolated").model_dump(),["run","verify"])
    job_key="job-"+job["id"]
    root=tmp_path/"dev"/"state"/"synthetic"
    record(root,"evaluate",{"root_run_family_id":"history-fixture","research_direction":"Local history"})
    history_key=next(iter(progress.history(tmp_path)))
    a=fixture_provider(tmp_path/"a","Collision",key=job_key)
    configure(monkeypatch,tmp_path,a)
    monkeypatch.setattr(progress,"execution_queue",queue_reader)
    monkeypatch.setenv("RESEARCHER_EXECUTION_HOME",str(qdir))
    before=(qdir/"queue.db").read_bytes()
    with TestClient(app) as c:
        old=c.get("/workspace/runs/"+job_key).json()
        assert old["job"]["id"]==job["id"]
        explicit_provider=read(c,{"source":"provider","key":job_key})
        explicit_job=read(c,{"source":"execution","key":job_key})
        assert explicit_provider["presentation"]["title"]=="Collision native"
        assert explicit_job["presentation"]["resource"]["kind"]=="execution"
        assert explicit_job["selection"]["step"]==0
        update(a,key=history_key)
        old=c.get("/workspace/runs/"+history_key).json()
        assert old["title"]=="Local history"
        explicit_provider=read(c,{"source":"provider","key":history_key})
        explicit_history=read(c,{"source":"history","key":history_key})
        assert explicit_provider["presentation"]["title"]=="Collision native"
        assert explicit_history["presentation"]["resource"]["kind"]=="run"
        assert explicit_history["scope"]["id"]!=explicit_provider["scope"]["id"]
    assert (qdir/"queue.db").read_bytes()==before
    assert all(r["method"] in ("explorer.runs","explorer.detail","explorer.presentation") for r in calls(a))


def test_absent_artifact_capability_marks_unavailable_and_preserves_inline(tmp_path,monkeypatch):
    a=fixture_provider(tmp_path/"a","No artifact",artifact=False)
    configure(monkeypatch,tmp_path,a)
    with TestClient(app) as c:
        r=read(c,request_scope())
        item=next(i for m in r["presentation"]["models"] if m["type"]=="artifact_list" for i in m["items"] if i["ref"]=="file")
        assert item["availability"]=="unavailable" and "handle" not in item
        assert preview(c,request_scope(),r,"file").status_code==404
        r=read(c,request_scope(loop=0,step=0))
        assert preview(c,request_scope(loop=0,step=0),r,ref_for(r,"Inline")).status_code==200
        assert preview(c,request_scope(loop=0,step=0),r,ref_for(r,"Provider file")).status_code==404
    assert not any(x["method"]=="explorer.artifact" for x in calls(a))


def test_native_resource_list_links_verified_same_provider(tmp_path,monkeypatch):
    a=fixture_provider(tmp_path/"a","Links",resource_links=True)
    configure(monkeypatch,tmp_path,a)
    with TestClient(app) as c:
        r=read(c,request_scope())
        links={link["ref"]:link for link in r["links"]}
        assert links[KEY]["scope"]["id"]==r["scope"]["id"]
        assert links["sub"]["kind"]=="stage" and links["sub"]["scope"]["id"]==r["scope"]["id"]
        assert "foreign" not in links
        update(a,malformed_child_collection=True)
        r=read(c,request_scope())
        assert "sub" in {link["ref"] for link in r["links"]}
        update(a,ambiguous=True)
        r=read(c,request_scope())
        assert "sub" not in {link["ref"] for link in r["links"]}
        update(a,ambiguous=False,truncated_listing=True)
        r=read(c,request_scope())
        assert "sub" not in {link["ref"] for link in r["links"]}


def test_invalid_scope_and_listing_parameters_fail_before_reader(tmp_path,monkeypatch):
    configure(monkeypatch,tmp_path)
    with TestClient(app) as c:
        for params in (
            {"source":"not_a_source","key":"x"},
            {"source":"provider","key":"."},
            {"source":"provider","key":"x","profile":"other"},
            {"source":"provider","namespace":"provider00","key":"x"},
            {"source":"provider","namespace":"provider0~","key":"x"},
            {"source":"provider","key":"bad\\name"},
            {"source":"provider","key":"bad\x01name"},
            {"source":"provider","key":"x","view":"unknown"},
            {"source":"journal","key":"journal-a","namespace":"provider0"},
            {"source":"history","key":"history-a","profile":"unexpected"},
            {"source":"history","key":"not-a-history"},
            {"source":"record","key":"x"},
            {"source":"record","key":"x","profile":"../p"},
            {"source":"archive","key":"a/b"},
            {"source":"archive","key":"a","step":-1},
        ):
            r=c.get(API+"/resource",params=params)
            assert r.status_code==422,(params,r.text)
        for params in (
            {"source":"workspace","profile":"p"},
            {"source":"archive","limit":1},
            {"source":"archive","live":True},
            {"source":"archive","cursor":"bad"},
            {"source":"archive","profile":"p"},
            {"source":"record","live":True},
            {"source":"record","cursor":"bad"},
            {"source":"workspace","limit":501},
        ):
            r=c.get(API+"/resources",params=params)
            assert r.status_code==422,(params,r.text)


def test_malformed_listing_and_duplicate_identity_isolated(tmp_path,monkeypatch):
    from web import ui_api
    def listed(**kw):
        valid={"id":"provider0~x","namespace":"provider0~","title":"Provider","kind":"Campaign",
               "trials":[{"id":"provider0~trial","loop":0,"step":1,"title":"Child"}, {"id":"bad"}, "invalid"],
               "parent":"provider0~parent"}
        duplicate={**valid,"title":"Duplicate"}
        return {"runs":[{"id":"bad"}, {"id":"x","namespace":7},
                        {"id":"x","namespace":"provider0~"},
                        valid,duplicate,{"id":"provider0~unlinked","namespace":"provider0~","parent":"bad"}],
                "alerts":["A source is unavailable"],"next_cursor":"example"}
    monkeypatch.setattr(progress,"runs",listed)
    with TestClient(app) as c:
        r=c.get(API+"/resources").json()
        assert len(r["runs"])==2
        assert len(r["alerts"])==5
        assert r["next_cursor"]=="example"
        assert r["runs"][0]["parent"]==ui_api.ResourceScope("provider","parent","provider0").id
        assert len(r["runs"][0]["trials"])==1
        assert "parent" not in r["runs"][1]


def test_bounded_json_original_errors_and_empty_run(tmp_path,monkeypatch):
    from web import ui_api
    configure(monkeypatch,tmp_path)
    scope={"source":"record","profile":"p","key":"r"}
    monkeypatch.setattr(service,"get_run_bundle",lambda *args: {"run":{"text_panels":[]},"detail":"x"*100})
    monkeypatch.setattr(ui_api,"MAX_DETAIL_BYTES",50)
    with TestClient(app) as c:
        assert c.get(API+"/resource",params=scope).status_code==413
        assert c.get(API+"/original",params=scope).status_code==413
        monkeypatch.setattr(ui_api,"MAX_DETAIL_BYTES",1024*1024)
        def failed(*args):
            raise OSError("private filesystem detail")
        monkeypatch.setattr(service,"get_run_bundle",failed)
        for endpoint in ("/resource","/original"):
            r=c.get(API+endpoint,params=scope)
            assert r.status_code==404 and "private filesystem" not in r.text
        monkeypatch.setattr(service,"get_run_bundle",lambda *args: {"run":{"text_panels":[]},"backend":{}})
        result=read(c,scope)
        assert result["selection"]["loops"][0]["steps"][0]["title"]=="Run summary"
        assert c.get(API+"/resource",params={**scope,"loop":0,"step":1}).status_code==404
        assert c.get(API+"/resource",params={**scope,"loop":1,"step":0}).status_code==404
    malformed={"id":"empty","title":"Empty","profile":"p","loops":[]}
    with TestClient(create_app(lambda: ({"empty":malformed},[]))) as c:
        empty=read(c,{"source":"archive","key":"empty"})
        assert empty["selection"]["loop"] is None
        assert empty["presentation"]["state"]=="empty"
        assert c.get(API+"/resource",params={"source":"archive","key":"empty","step":0}).status_code==404
        assert c.get(API+"/resources",params={"source":"record"}).status_code==404


def test_projection_cache_eviction_copies_and_json_limit():
    import pytest
    from fastapi import HTTPException
    from web.ui_api import _ProjectionCache, _bounded
    c=_ProjectionCache(max_entries=2,max_bytes=100)
    c.put("a",{"v":[1]}); c.put("b",{"v":[2]})
    r=c.get("a");r["v"].append(9)
    assert c.get("a")=={"v":[1]}
    c.put("c",{"v":[3]})
    assert c.get("b") is None
    c.put("a",{"v":[4]})
    assert c.get("a")=={"v":[4]}
    c.put("giant",{"v":"x"*200})
    c.put("bad",{"v":float("nan")})
    assert c.get("giant") is None and c.get("bad") is None
    with pytest.raises(HTTPException) as invalid:
        _bounded({"v":float("inf")},100,"Exceeded")
    assert invalid.value.status_code==422
    with pytest.raises(HTTPException) as large:
        _bounded({"v":"x"*200},100,"Exceeded")
    assert large.value.status_code==413


def test_malformed_nested_trials_do_not_invent_or_discard_good_resource(tmp_path, monkeypatch):
    configure(monkeypatch, tmp_path)
    good = {"id": "provider0~trial", "loop": 0, "step": 1, "title": "Good child"}
    rows = [
        {"id": "provider0~a", "namespace": "provider0~", "title": "Malformed collection", "trials": 42},
        {"id": "provider0~b", "namespace": "provider0~", "title": "Mixed collection",
         "trials": [good, good, {**good, "id": "negative", "loop": -1},
                    {**good, "id": "bool", "step": True}, {**good, "id": "huge", "step": 2**53},
                    {**good, "id": "a/b"}, "not an object"]},
    ]
    monkeypatch.setattr(progress, "runs", lambda **_: {"runs": rows, "alerts": []})
    with TestClient(app) as c:
        raw = c.get(API + "/resources")
        assert raw.status_code == 200, raw.text
        doc = raw.json()
        assert [r["key"] for r in doc["runs"]] == ["a", "b"]
        assert doc["runs"][0]["trials"] == []
        assert [t["legacy_id"] for t in doc["runs"][1]["trials"]] == ["provider0~trial"]


def test_record_link_candidates_are_explicit_scope_bound_and_bounded():
    from web.ui_api import ResourceScope, _record_link_candidates
    scope = ResourceScope("provider", "trial", namespace="provider0")
    assert _record_link_candidates(None, scope) == []
    assert _record_link_candidates({"record_ids": ["alpha"]}, scope) == []
    assert _record_link_candidates({"profile": "alpha", "record_ids": "record"}, scope) == []
    assert _record_link_candidates({"profile": "alpha", "record_ids": ["x"]},
                                   ResourceScope("record", "y", profile="alpha")) == []
    assert _record_link_candidates({"profile": "wrong/profile", "record_ids": ["x"]}, scope) == []
    detail = {"profile": "alpha", "record_ids": ["x", "x", 3, "../y", "z", ".", "a/b"]}
    candidates = _record_link_candidates(detail, scope)
    assert candidates == [ResourceScope("record", k, profile="alpha").public() for k in ("x", "z")]
    assert len(_record_link_candidates({"profile":"alpha","record_ids":[f"r{i}" for i in range(700)]}, scope)) == 500
