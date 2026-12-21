import json
from subprocess import TimeoutExpired
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from core import campaigns
from core.graph.nodes.store_results import store_results_node
from core.results import ExperimentStore
from researcher import run
from researcher.execution.sdk import Researcher
from web import progress


def test_campaign_lifecycle(monkeypatch):
    config = {"profile": "test", "research_direction": "direction", "variants": [{}, {}]}
    monkeypatch.setattr(campaigns, "load_campaign_config", lambda _: config)
    monkeypatch.setattr(campaigns, "load_profile", lambda _: {"name": "test"})
    monkeypatch.setattr(campaigns, "_resolve_campaign_base",
                        lambda *_: ({"record_id": "parent"}, {"proposals": [{"name": "sample"}]}))
    statuses = []
    monkeypatch.setattr(campaigns, "_persist_campaign_record", lambda _, **kw: statuses.append(kw["status"]))
    summary = campaigns.run_campaign("demo", dry_run=True)
    assert len({v["key"] for v in summary["variants"]}) == 2
    assert not statuses
    monkeypatch.setattr(campaigns, "save_proposal_seed", Mock(return_value={"record_id": "seed"}))
    monkeypatch.setattr(campaigns, "run_pipeline_graph", Mock(side_effect=RuntimeError("trial failed")))
    with pytest.raises(RuntimeError, match="trial failed"):
        campaigns.run_campaign("demo")
    assert statuses == ["running", "failed"]
    monkeypatch.setattr(campaigns, "run_pipeline_graph", Mock(return_value={"stored_result_ids": ["result"]}))
    completed = campaigns.run_campaign("demo")
    assert statuses[-1] == "completed"
    assert [r["variant_id"] for r in completed["runs"]] == [v["key"] for v in summary["variants"]]
    config["variants"] = [{"key": "same"}] * 2
    with pytest.raises(ValueError, match="unique"):
        campaigns.run_campaign("demo", dry_run=True)


def test_failed_write_is_not_stored(monkeypatch):
    monkeypatch.setattr(ExperimentStore, "save", Mock(side_effect=RuntimeError("offline")))
    monkeypatch.setattr("core.graph.nodes.store_results.MemoryService.for_profile", Mock())
    monkeypatch.setattr("core.graph.nodes.store_results.build_memory_records_for_state", Mock(return_value=[]))
    result = dict(experiment_id="a", mlflow_run_id="existing")
    state = store_results_node({"experiment_results": [result]}, {"name": "test"})
    assert state["stored_result_ids"] == []
    assert "offline" in state["errors"][0]


@pytest.mark.parametrize("step", [None, {}, {"provider": "missing", "method": "go"}])
def test_bad_steps_before_journal(tmp_path, step):
    campaign = tmp_path / "example.json"
    campaign.write_text(json.dumps(dict(api="researcher/1", providers={"p": "p.json"}, steps=[step])))
    (tmp_path / "p.json").write_text(json.dumps(dict(api="researcher/1", command=["noop"], methods=["go"])))
    with pytest.raises(ValueError, match="Invalid campaign step"):
        run(campaign, tmp_path / "run.db")
    assert not (tmp_path / "run.db").exists()


@pytest.mark.parametrize("plan", ["abc", ["", "test"], ["one", "one"], ["nested/name"]])
def test_bad_adapter_plan(tmp_path, plan):
    adapter = Mock(catalog={"sample": {}})
    adapter.plan.return_value = plan
    sdk = Researcher(tmp_path, adapter=adapter)
    with pytest.raises(ValueError, match="Invalid stage plan"):
        sdk.submit("sample")
    assert not sdk.jobs()


def test_incomplete_history_and_timeout(tmp_path, monkeypatch):
    folder = tmp_path / "dev/state/test/history"
    folder.mkdir(parents=True)
    (folder / "one.json").write_text(json.dumps({"state": None}))
    (folder / "two.json").write_text(json.dumps({"state": {}, "date": "today", "stage": "trial", "writes": []}))
    assert len(next(iter(progress.history(tmp_path).values()))) == 1
    plugin = Mock()
    plugin.call.side_effect = TimeoutExpired("provider", 1)
    monkeypatch.setattr(progress, "extensions", lambda: [("", plugin)])
    with pytest.raises(HTTPException) as error:
        progress.extension("sample", "explorer.detail")
    assert error.value.status_code == 504
