from pathlib import Path

from fastapi.testclient import TestClient

from researcher import run
from web.app import app


def test_no_plugins(tmp_path, monkeypatch):
    monkeypatch.delenv("RESEARCHER_EXPLORERS",raising=False)
    monkeypatch.setenv("RESEARCHER_JOURNALS",str(tmp_path))
    monkeypatch.setenv("RESEARCHER_EXECUTION_HOME",str(tmp_path/"empty"))
    db = tmp_path/"example.db"
    for name in ["mae","rmse"]:
        path = Path(__file__).resolve().parents[1]/"examples"/(name+".json")
        run(path,db,limit=1)
        assert run(path,db)["wins"] == 3
        with TestClient(app) as client:
            assert client.get("/").status_code == 200
            assert client.get("/workspace/devices").json() == []
            assert any(x["id"]=="journal-example" for x in client.get("/workspace/runs").json()["runs"])
            steps = client.get("/workspace/runs/journal-example").json()["loops"][0]["steps"]
            assert len(steps)==4 and steps[-1]["state"]["wins"]==3
            assert steps[0]["metrics"]["linear"] < steps[0]["metrics"]["constant"]
            assert len(steps[0]["files"][0]["value"])==120
            assert client.get("/workspace/runs/provider0~missing").status_code==404
        db.rename(tmp_path/(name+".db"))

def test_missing_extension(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHER_EXPLORERS",str(tmp_path/"absent.json"))
    with TestClient(app) as client:
        assert "provider0 unavailable" in client.get("/workspace/runs").json()["alerts"]
