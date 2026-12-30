import json
from unittest.mock import Mock

from fastapi.testclient import TestClient
from researcher.journal import CampaignJournal
from web import progress
from web.app import app


def test_history_list_reuses_only_unchanged_metadata(tmp_path, monkeypatch):
    folder = tmp_path / "dev/state/example/history"
    folder.mkdir(parents=True)
    path = folder / "step.json"
    state = dict(
        campaign_id="run", trial_context=dict(id="t", name="first"), payload="x" * 10000
    )
    item = dict(
        state=state, stage="execute_experiment", writes=["payload"], date="2026"
    )
    path.write_text(json.dumps(item))
    read = Mock(wraps=progress.read)
    monkeypatch.setattr(progress, "read", read)
    first = progress.history(tmp_path, summary=True)
    assert first == progress.history(tmp_path, summary=True)
    read.assert_called_once()
    assert "payload" not in json.dumps(first, default=str)
    (key,) = first
    assert not progress.history(tmp_path, wanted="history-unrelated")
    read.assert_called_once()
    full = progress.history(tmp_path, wanted=key)
    assert full[key][0][-1] == item

    def trials(groups):
        return progress.campaign_trials(
            key, progress.timeline(key, groups[key])["loops"], "example"
        )

    assert trials(first) == trials(full)
    item["error"] = "invalid"
    path.write_text(json.dumps(item))
    assert trials(progress.history(tmp_path, summary=True))[0]["status"] == "failed"
    path.unlink()
    assert not progress.history(tmp_path, summary=True)


def test_compact_journal_preserves_detail(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCHER_JOURNALS", str(tmp_path))
    journal = CampaignJournal(tmp_path / "demo.db")
    with journal.writer() as writer:
        writer.resume("demo", {})
        writer.append(
            1,
            "demo",
            json.dumps(dict(_view={"metrics": {"score": 0}}, data="x" * 5000)),
        )
    with TestClient(app) as client:
        url = "/workspace/runs/journal-demo"
        full = client.get(url).json()
        response = client.get(
            url + "?compact=true", headers={"Accept-Encoding": "gzip"}
        )
        assert response.headers["content-encoding"] == "gzip"
        compact = response.json()
        step = compact["loops"][0]["steps"][0]
        assert "output" not in step
        step["output"] = step["state"]
        assert compact == full
