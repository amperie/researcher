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
