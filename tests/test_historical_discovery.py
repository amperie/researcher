from unittest.mock import patch

import mongomock
import pytest
from bson import ObjectId

from web import historical, service


def test_read_without_profiles(monkeypatch):
    client = mongomock.MongoClient()
    db = client.researcher
    db.old_experiments.insert_one(dict(_id="trial/1", profile="old", experiment_id="trial", metrics={"accuracy": 0.75}))
    db.old_experiments.insert_one(dict(profile="old", snapshot="s", condition="c"))
    db.old_memory.insert_one(dict(_id=ObjectId(), domain="old", record_id="memo", object_type="experiment_result"))
    monkeypatch.setenv("RESEARCHER_HISTORY_DATABASES", "researcher")
    with patch.object(historical.pymongo, "MongoClient", return_value=client):
        rows = list(historical.rows(None, 10))
        assert {row["stored_id"] for row in rows} == {"trial", "memo"}
        for row in rows:
            key = row["record_id"]
            record = service.get_run_bundle("old", key)["run"]["record"]
            assert record["record_id"] == key and record["read_only"]
            if row["stored_id"] == "trial":
                assert record["content"]["metrics"] == {"accuracy": 0.75}
            with pytest.raises(KeyError):
                historical.get("other", key)
