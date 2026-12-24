import json
from fastapi.testclient import TestClient
from navigator.app import create_app
from navigator.archive import collect,fields
from navigator.evidence import local_code

def test_run_to_evidence_to_answer(tmp_path):
    directory=tmp_path/"dev/state/lab"
    directory.mkdir(parents=True)
    for stage,direction in [("ideate","First direction"),("evaluate","Follow-up")]:
        (directory/f"after_{stage}.json").write_text(json.dumps(dict(root_run_family_id="root",root_research_direction="Signal study",
            research_direction=direction,ideas=[{"name":"Control"}], evaluation_summary={"accuracy":0,"supported":False},
            prompt="Compare the control.",errors=["Timed out"])))
    def answer(profile,question,evidence):
        assert profile=="lab" and "Timed out" in evidence
        return "An experiment timed out."
    with TestClient(create_app(lambda:collect(tmp_path,False),answer)) as client:
        rows=client.get("/runs").json()["runs"]
        assert len(rows)==1 and rows[0]["count"]==2
        url="/runs/"+rows[0]["id"]
        detail=client.get(url).json()
        step=next(l["steps"][0] for l in detail["loops"] if l["title"]=="Follow-up")
        assert [item["text"] for item in step["groups"]["Evaluation"]]==["0","No"]
        assert step["groups"]["Prompt"][0]["text"]=="Compare the control."
        result=client.post(url+"/ask",json={"question":"What timed out?"}).json()
        assert result["sources"] and "timed out" in result["answer"]
        assert client.get("/runs/missing").status_code==404
        assert client.post(url+"/ask",json={"question":""}).status_code==422

def test_unreadable_and_private_fields(tmp_path):
    d=tmp_path/"dev/state/test"
    d.mkdir(parents=True)
    (d/"after_evaluate.json").write_text("{")
    families,alerts=collect(tmp_path,False)
    assert not families and alerts
    assert not list(fields({"api_key":"secret","nested":{"type":"thinking","thinking":"private"}}))
    assert local_code(tmp_path,{"script_path":__file__}) is None


def test_scoped_snapshot_joins_unambiguous_legacy_memory_and_job(tmp_path, monkeypatch):
    from core.utils import profile_loader
    from core.results import ExperimentStore
    from core.graph import checkpoints
    run = "a"*32
    directory = tmp_path/"dev/state/lab"
    data = dict(root_run_family_id="root", research_direction="Signal study", experiment_id="exp")
    checkpoints.write(directory,"evaluate",{**data,"checkpoint_run_id":run})
    monkeypatch.setattr(profile_loader,"list_profiles",lambda:["lab"])
    monkeypatch.setattr(profile_loader,"load_profile_cached",lambda _: {})
    monkeypatch.setattr(ExperimentStore,"archive",staticmethod(lambda _:iter([("lab",True,{
        "record_id":"record","_id":"record","object_type":"evaluation_summary","metadata":data,
        "content":{"metrics":{"acc":0.5}}})])))
    job=tmp_path/"dev/experiments/lab/jobs/demo"
    job.mkdir(parents=True)
    (job/"payload.json").write_text(json.dumps(data))
    (job/"stdout.log").write_text("linked log")
    families,alerts=collect(tmp_path,True)
    loops=next(iter(families.values()))["loops"]
    assert len(loops)==1
    assert {s["source"] for s in loops[0]["steps"]}=={
        "Saved checkpoint (file date)","Research memory","Local job archive"}


def test_legacy_checkpoint_never_folded_into_later_scoped_run(tmp_path):
    from core.graph import checkpoints
    directory=tmp_path/"dev/state/lab"
    directory.mkdir(parents=True)
    data=dict(root_run_family_id="root",research_direction="Same direction")
    (directory/"after_evaluate.json").write_text(json.dumps(data))
    checkpoints.write(directory,"evaluate",{**data,"checkpoint_run_id":"a"*32})
    families,alerts=collect(tmp_path,False)
    assert len(next(iter(families.values()))["loops"])==2


def test_ambiguous_archive_is_not_attributed_to_newer_scoped_run(tmp_path,monkeypatch):
    from core.utils import profile_loader
    from core.results import ExperimentStore
    from core.graph import checkpoints
    directory=tmp_path/"dev/state/lab"
    directory.mkdir(parents=True)
    data=dict(root_run_family_id="root",research_direction="Same direction")
    (directory/"after_evaluate.json").write_text(json.dumps(data))
    checkpoints.write(directory,"evaluate",{**data,"checkpoint_run_id":"a"*32})
    monkeypatch.setattr(profile_loader,"list_profiles",lambda:["lab"])
    monkeypatch.setattr(profile_loader,"load_profile_cached",lambda _: {})
    monkeypatch.setattr(ExperimentStore,"archive",staticmethod(lambda _:iter([("lab",False,{
        "_id":"record","object_type":"evaluation_summary",**data,"metrics":{"acc":0.5}})])))
    families,_=collect(tmp_path,True)
    loops=next(iter(families.values()))["loops"]
    assert len(loops)==3
    assert all(len({s["source"] for s in loop["steps"]})==1 for loop in loops)
