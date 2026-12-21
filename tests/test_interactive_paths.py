import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest
import main
from researcher.execution.lineage import campaign
from tests.test_cli_paths import cli


def test_scientific_lineage_and_terminal_snapshot(cli, monkeypatch):
    profile, graph, _ = cli
    profile["scientific_research"] = True
    adapter = Mock()
    monkeypatch.setattr("core.plugins.loader.load_adapter", lambda p: adapter)
    monkeypatch.setattr(main, "_print_results", Mock())
    adapter.begin_loop.return_value = dict(campaign_id="child", scientific_state={"step": 1})
    adapter.save_snapshot.return_value = {"step": 2}
    prior = campaign.get()

    def run():
        return main.run_pipeline_graph("sample", profile, initial_state={}, start_node="research")

    graph.invoke.side_effect = lambda state: {"active": campaign.get()}
    assert run() == {"active": "child", "scientific_state": {"step": 2}}
    assert adapter.save_snapshot.call_args.args[2] == "loop_complete"
    assert campaign.get() == prior
    graph.invoke.side_effect = RuntimeError("pipeline failed")
    adapter.save_snapshot.side_effect = OSError("offline")
    with pytest.raises(RuntimeError, match="pipeline failed"):
        run()
    assert adapter.save_snapshot.call_args.args[2] == "loop_failed"
    assert adapter.save_snapshot.call_args.kwargs["failed"]
    assert campaign.get() == prior


@pytest.mark.parametrize(
    "flag,fn",
    [
        ("--handoff", "resolve_run_handoff_seed"),
        ("--proposal-seed", "resolve_proposal_seed"),
        ("--next-step", "resolve_next_step_seed"),
    ],
)
def test_saved_seed_resolution(flag, fn, monkeypatch):
    args = main.parse_args(["--profile", "sample", flag, "id"])
    seed = {"research_direction": "question"}
    monkeypatch.setattr(main, fn, Mock(side_effect=[seed, ValueError("missing")]))
    assert main._resolve_initial_seed({}, "sample", args) == seed
    with pytest.raises(SystemExit):
        main._resolve_initial_seed({}, "sample", args)


def test_brainstorm_menu(monkeypatch):
    paths = ["other.yaml", "folder/session.sample.yaml"]
    monkeypatch.setattr("builtins.input", Mock(side_effect=["", "1", "x", "0"]))

    def load():
        return main._load_brainstorm_config_for_cli(
            profile_name="sample",
            path=None,
            load_brainstorm_config_fn=str,
            list_brainstorm_configs_fn=lambda: paths,
            error_type=ValueError,
        )

    assert load() == paths[1]
    assert load() == paths[0]
    for _ in range(2):
        with pytest.raises(SystemExit):
            load()
    paths.pop()
    assert load() == paths[0]


@pytest.mark.parametrize("change", [None, "bad", "[]", '{"goal":"new"}'])
def test_plan_edits(change, monkeypatch):
    files = []

    def edit(args, **kwargs):
        files.append(Path(args[-1]))
        if change:
            files[-1].write_text(change)

    monkeypatch.setenv("EDITOR", "test-editor")
    monkeypatch.setattr(subprocess, "run", edit)
    state = main._edit_brainstorm_plan({"plan_draft": {"goal": "old"}}, {})
    assert not files[0].exists()
    if change and change.startswith("{"):
        assert state["plan_draft"]["goal"] == "new"
        assert "execution_handoff" in state
    else:
        assert state == {"plan_draft": {"goal": "old"}}


def test_interactive_output(capsys):
    spinner = main._BrainstormSpinner()
    spinner.start("working")
    spinner.stop()
    assert spinner._thread is None
    result = main._format_brainstorm_cli_output(
        "[checkpoint]\n[researcher] note\n[other] still here\nGoal: test\nplain\n"
    )
    for token in ("CHECKPOINT", "note", "still here", "test", "plain"):
        assert token in result
