import io
import os
import subprocess
from unittest.mock import Mock

import pytest
from core.plugins import external_tasks as tasks
from core.graph.nodes import validate


@pytest.mark.parametrize(
    "code,stdout,stderr,error",
    [
        (0, "log only", "", "no JSON"),
        (0, '{"error":"invalid"}', "", "invalid"),
        (1, "junk\n{broken", "failed", "broken"),
        (3, "", "x" * 1300 + "end", "end"),
        (0, "progress\nlog\n{}", "progress\nwarning", None),
    ],
)
def test_worker_protocol(code, stdout, stderr, error, tmp_path, monkeypatch):
    python = tmp_path / "python executable"
    python.touch()
    proc = Mock(stdout=io.StringIO(stdout), stderr=io.StringIO(stderr), returncode=code)
    launch = Mock(return_value=proc)
    monkeypatch.setattr(tasks.subprocess, "Popen", launch)
    monkeypatch.setattr(tasks.terminal_progress, "handle_progress_line", lambda s: s == "progress")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join((str(tmp_path.resolve()), "existing")))
    monkeypatch.setenv("PYTHONHOME", "host-interpreter")
    log = Mock()

    def run():
        return tasks.call_external_task(
            "sample",
            {},
            python=str(python),
            timeout=2,
            plugin_name="sample",
            logger_prefixes=[],
            pythonpath_entries=[tmp_path, tmp_path],
            log=log,
        )

    if error:
        with pytest.raises(RuntimeError, match=error):
            run()
    else:
        assert run() == {}
        assert log.info.call_count == 2
    assert "PYTHONHOME" not in launch.call_args.kwargs["env"]
    assert launch.call_args.args[0][0] == str(python)
    assert launch.call_args.kwargs["env"]["PYTHONPATH"].split(os.pathsep) == [
        str(tmp_path.resolve()),
        "existing",
    ]


def test_worker_timeout_reaps_process(monkeypatch):
    proc = Mock(stdout=None, stderr=None)
    proc.stdin.write.side_effect = BrokenPipeError
    proc.wait.side_effect = [subprocess.TimeoutExpired("demo", 1), -1]
    monkeypatch.setattr(tasks.subprocess, "Popen", Mock(return_value=proc))
    with pytest.raises(RuntimeError, match="timed out"):
        tasks.call_external_task(
            "demo", {}, python="python", timeout=1, plugin_name="test", logger_prefixes=[]
        )
    proc.kill.assert_called_once()
    assert proc.wait.call_count == 2


def test_validation_worker_contract(monkeypatch, tmp_path):
    runner = tmp_path / "python executable"
    runner.touch()
    task = Mock(return_value={"output": "1 passed"})
    monkeypatch.setattr(validate, "run_task", task)
    output = validate._run_tests(
        "python -m pytest",
        "check.py",
        15,
        runtime_spec={"python": str(runner)},
        script_source="x=1",
        test_source="assert True",
    )
    assert validate._pytest_output_passed(output)
    payload = task.call_args.args[0]["payload"]
    assert payload["cmd_prefix"] == [str(runner), "-m", "pytest"]
    assert payload["staged_files"]["check.py"] == "assert True"
    assert validate._preflight_validation_error("if:")
    failed = Mock(side_effect=[subprocess.TimeoutExpired("run", 1), OSError("bad")])
    monkeypatch.setattr(subprocess, "run", failed)
    assert "TIMEOUT" in validate._run_tests("pytest", "check.py", 1)
    assert "ERROR" in validate._run_tests("pytest", "check.py", 1)
