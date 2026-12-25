from unittest.mock import patch

import mongomock
import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

from core import historical
from web import service
from web.app import app


def test_read_without_profiles(monkeypatch):
    client = mongomock.MongoClient()
    db = client.researcher
    db.old_experiments.insert_one(dict(_id="trial/1", profile="old", experiment_id="trial", metrics={"accuracy": 0.75}))
    db.old_experiments.insert_one(dict(profile="old", snapshot="s", condition="c"))
    db.old_memory.insert_one(dict(_id=ObjectId(), domain="old", record_id="memo", object_type="experiment_result"))
    monkeypatch.setenv("RESEARCHER_HISTORY_DATABASES", "researcher")
    with patch("core.results.pymongo.MongoClient", return_value=client):
        rows = list(historical.rows(None, 10))
        assert {row["stored_id"] for row in rows} == {"trial", "memo"}
        monkeypatch.setattr(service, "list_profiles", lambda: [])
        with TestClient(app) as http:
            legacy = http.get("/api/runs?limit=500").json()
            current = http.get("/api/presentation/v1/resources?source=record").json()
            assert legacy["alerts"] == current["alerts"] == []
            assert legacy["runs"] == [row["legacy"] for row in current["runs"]]
            assert len(legacy["runs"]) == 2
        for row in rows:
            key = row["record_id"]
            record = service.get_run_bundle("old", key)["run"]["record"]
            assert record["record_id"] == key and record["read_only"]
            if row["stored_id"] == "trial":
                assert record["content"]["metrics"] == {"accuracy": 0.75}
            with pytest.raises(KeyError):
                historical.get("other", key)


def test_historical_family_evidence_is_scoped(monkeypatch):
    client = mongomock.MongoClient()
    coll = client.researcher.old_memory
    metadata = {"root_run_family_id": "one"}
    anchor = {"domain": "old", "object_type": "pipeline_run", "metadata": metadata}
    coll.insert_one({**anchor, "record_id": "run"})
    for name, domain, family in [("included", "old", "one"), ("foreign", "other", "one"),
                                 ("different", "old", "two")]:
        coll.insert_one({"domain": domain, "object_type": "idea", "record_id": name,
                         "metadata": {"root_run_family_id": family}})
    monkeypatch.setenv("RESEARCHER_HISTORY_DATABASES", "researcher")
    with patch("core.results.pymongo.MongoClient", return_value=client):
        key = next(historical.rows("old", 10))["record_id"]
        def evidence():
            return service.get_run_bundle("old", key)["backend"]["mongo"]["related_records"]
        assert [item["record_id"] for item in evidence()] == ["included"]
        coll.insert_one({**anchor, "record_id": "ambiguous"})
        assert evidence() == []
        coll.update_one({"record_id": "run"}, {"$set": {
            "content.planning_evidence_ids": ["included", "foreign", "missing"]}})
        assert [item["record_id"] for item in evidence()] == ["included"]
