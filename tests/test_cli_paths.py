import json
import os
import sys
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
import main
import run_node
from core import brainstorm
from core.graph import builder
from core.maintenance import dev_cleanup
from core.utils import profile_loader


@pytest.fixture
def cli(monkeypatch, tmp_path):
    profile = dict(name="sample", pipeline=dict(steps=["research", "ideate"]))
    monkeypatch.setattr(profile_loader, "list_profiles", lambda: ["sample"])
    monkeypatch.setattr(profile_loader, "load_profile", lambda _: profile)
    for mod in [main, run_node]:
        monkeypatch.setattr(mod, "dev_path", lambda *parts: tmp_path.joinpath(*parts))
    for mod in [main, run_node]:
        monkeypatch.setattr(mod, "run_periodic_dev_cleanup", lambda: NS(skipped=True))
    monkeypatch.setattr(main, "setup_logging", Mock())
    monkeypatch.setattr(main, "_configure_output", Mock())
    monkeypatch.setattr("core.utils.stdio.configure_output", Mock())
    graph = Mock()
    monkeypatch.setattr(builder, "build_graph", lambda *a, **kw: graph)

    def invoke(args, answers=("",), module=main):
        monkeypatch.setattr(sys, "argv", ["demo", *args])
        monkeypatch.setattr("builtins.input", Mock(side_effect=answers))
        module.main()

    return profile, graph, invoke


@pytest.mark.parametrize("mode,n", [([], 1), (["--loop"], 2), (["--run-next-steps-once"], 3)])
def test_cli_loop(cli, tmp_path, mode, n):
    profile, graph, invoke = cli
    steps = [dict(title=t, rationale="reason", suggested_direction=t) for t in ("second", "third")]
    result = dict(
        next_steps=steps,
        next_step_selection=dict(dropped=steps),
        errors=["warning"],
        evaluation_summary=dict(best_proposal="A", best_metric_name="score", best_metric_value=0.8),
    )
    graph.invoke.side_effect = [result] + [{}] * (n - 1)
    invoke(
        [
            "--direction",
            "first",
            "--campaign-id",
            "id",
            "--force-dataset-refresh",
            "--local-results-dir",
            str(tmp_path),
            *mode,
        ]
    )
    states = [c.args[0] for c in graph.invoke.call_args_list]
    assert [s["research_direction"] for s in states] == ["first", "second", "third"][:n]
    assert len({s["root_run_family_id"] for s in states}) == 1
    assert (tmp_path / "state/sample/after_ideate.json").is_file()


def test_director_cli(cli, tmp_path):
    profile, graph, invoke = cli
    profile["director"] = {"enabled": True}
    graph.invoke.return_value = {}
    invoke(["--direction", "first", "--loop", "--skip-research"])
    assert graph.invoke.call_count == 1
    assert (
        json.loads((tmp_path / "state/sample/after_director.json").read_text())["director_decision"]["action"]
        == "stop"
    )


@pytest.mark.parametrize(
    "args",
    [
        "--loop --run-next-steps-once --direction A",
        "--start-node other",
        "--direction A --next-step n",
        "--start-node ideate",
        "--resume-from a --resume-snapshot b",
        "--resume-from a --direction A",
        "--resume-snapshot absent --start-node ideate",
    ],
)
def test_invalid_flags(cli, args):
    _, graph, invoke = cli
    with pytest.raises(SystemExit):
        invoke(args.split())
    graph.invoke.assert_not_called()


def test_seed_sources(cli, monkeypatch, tmp_path):
    profile, graph, invoke = cli
    graph.invoke.return_value = {}
    for flag, name in [
        ("handoff", "resolve_run_handoff_seed"),
        ("proposal-seed", "resolve_proposal_seed"),
        ("next-step", "resolve_next_step_seed"),
        ("resume-from", "build_resume_state"),
    ]:
        monkeypatch.setattr(main, name, Mock(return_value=dict(research_direction=flag)))
        invoke(["--" + flag, "id"], ["", ""])
        assert graph.invoke.call_args.args[0]["research_direction"] == flag
    path = tmp_path / "copy.json"
    main._write_state_snapshot("sample", "research", dict(research_direction="resume", research_summary="ok"))
    invoke(["--resume-snapshot", "auto"], ["2", ""])
    assert graph.invoke.call_args.args[0]["research_direction"] == "resume"
    for value in ("{", "[]"):
        path.write_text(value)
        with pytest.raises(ValueError):
            main._load_resume_snapshot("sample", profile, "ideate", str(path))


def test_lists_and_node(cli, monkeypatch, tmp_path, capsys):
    _, _, invoke = cli
    invoke(["--list-profiles"])
    invoke(["--list-nodes"])
    monkeypatch.setattr(
        run_node,
        "STEP_REGISTRY",
        {"research": lambda state, p: dict(summary="ok", data=[1, 2], metrics={"x": 1})},
    )
    invoke(["--list"], module=run_node)
    invoke(["research", "--profile", "sample", "--direction", "new"], module=run_node)
    path = tmp_path / "state/sample/after_research.json"
    assert json.loads(path.read_text())["summary"] == "ok"
    invoke(["research", "--state-file", str(path), "--no-save"], module=run_node)
    invoke([], ["bad", "1", "1", "new", "sample", "n"], module=run_node)
    assert "research" in capsys.readouterr().out


def test_brainstorm_cli(cli, monkeypatch, capsys):
    _, _, invoke = cli
    engine = Mock()
    engine.run_until_pause.return_value = {"status": "paused"}
    engine.apply_command.side_effect = [{"status": "paused"}, {"status": "approved_for_execution"}]
    monkeypatch.setattr(brainstorm, "BrainstormEngine", Mock(return_value=engine))
    monkeypatch.setattr(main, "_load_brainstorm_config_for_cli", Mock(return_value={}))
    for name in ["create_brainstorm_state", "persist_brainstorm_session", "resolve_brainstorm_seed"]:
        monkeypatch.setattr(brainstorm, name, Mock(return_value={}))
    execute = Mock(return_value=("research", {}))
    monkeypatch.setattr(brainstorm, "execute_brainstorm_handoff", execute)
    invoke(["--mode", "brainstorm", "--direction", "demo"], ["help", "", "execute"])
    execute.assert_called_once()
    assert brainstorm.HELP_TEXT.rstrip() in capsys.readouterr().out


def test_expiry_keeps_active_jobs_and_newest(monkeypatch, tmp_path):
    cfg = NS(
        dev_root=tmp_path,
        experiments_dir=tmp_path / "experiments",
        maintenance={"dev_cleanup": {"state_keep_latest": 1}},
    )
    monkeypatch.setattr(dev_cleanup, "get_config", lambda: cfg)

    def old(name, value="{}"):
        p = tmp_path / name
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_text(value)
        os.utime(p, (1, 1))
        return p

    old_files = [
        old(n) for n in ("state/a/after_prev.json", "papers/a.digest", "experiments/a/tests/test_b.py")
    ]
    keep = old("state/a/after_last.json")
    os.utime(keep, (2, 2))
    for status in ("running", "failed"):
        old(
            f"experiments/a/jobs/{status}/status.json",
            json.dumps(dict(status=status, updated_at="2001-01-01T00:00:00Z")),
        )
    now = datetime.now(timezone.utc)
    summary = dev_cleanup.run_periodic_dev_cleanup(now=now)
    assert not summary.errors
    assert keep.exists() and not any(p.exists() for p in old_files)
    assert (cfg.experiments_dir / "a/jobs/running").exists()
    assert not (cfg.experiments_dir / "a/jobs/failed").exists()
    assert dev_cleanup.run_periodic_dev_cleanup(now=now).skipped
