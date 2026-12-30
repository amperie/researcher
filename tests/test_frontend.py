from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from web import progress, service
from web.app import app
from web.frontend import app as frontend


def test_direct_frontend(monkeypatch):
    assert frontend is app
    provider = Mock()
    provider.call.side_effect = [
        {"runs": [dict(id="sample", kind="Study", profile="alpha",
                       links=[dict(id="plan")])]},
        {"id": "sample", "loops": []},
        [{"correct": True}],
    ]
    monkeypatch.setattr(progress, "extensions", lambda: [("", provider)])
    monkeypatch.setattr(progress, "execution_queue", lambda: None)
    monkeypatch.setattr(progress, "history", lambda _, **kwargs: {})
    monkeypatch.setenv("RESEARCHER_JOURNALS", "")
    with TestClient(app) as ui:
        assert "director.svg" in ui.get("/").text
        row, = ui.get("/workspace/runs").json()["runs"]
        assert row["id"] == "sample" and row["links"][0]["id"] == "plan"
        assert ui.get("/workspace/runs/sample").json()["id"] == "sample"
        assert ui.get("/workspace/runs/sample/artifacts/item").json()[0]["correct"]
        assert ui.get("/workspace/runs/unknown~sample").status_code == 404


def test_ownerless_records_read_only(monkeypatch):
    store = Mock()
    store.find.return_value = [dict(record_id="abc", title="Old", domain="", metadata={})]
    monkeypatch.setenv("RESEARCHER_UNASSIGNED_SOURCE", "alpha")
    monkeypatch.setattr(service, "load_profile", lambda name: {"name": name})
    monkeypatch.setattr(service, "get_memory_document_store", lambda profile: store)
    row, = service._unassigned(1)
    assert row["read_only"] and row["profile_name"] == "Unassigned"
    store.find.assert_called_once_with({"domain": "", "object_type": "pipeline_run"}, limit=1)
    service.get_run_bundle("Unassigned", "abc")
    store.find.assert_called_with({"domain": "", "object_type": "pipeline_run", "record_id": "abc"}, limit=1)
    monkeypatch.delenv("RESEARCHER_UNASSIGNED_SOURCE")
    with pytest.raises(KeyError):
        service.get_run_bundle("Unassigned", "abc")
