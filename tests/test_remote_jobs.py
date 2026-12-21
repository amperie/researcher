import sys
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from core.plugins import job_runner as jobs


@pytest.fixture
def ray(monkeypatch):
    runtime = Mock()
    monkeypatch.setitem(sys.modules, "ray", runtime)
    return runtime


def test_remote_initialization(ray):
    cfg = NS(ray_mode="remote", ray_namespace="lab", ray_address="auto")
    ray.is_initialized.side_effect = [False, True]
    ray.get_runtime_context.return_value = NS(node=NS(address_info={"webui_url": " url "}))
    assert jobs._ensure_ray(cfg) is jobs._ensure_ray(cfg) is ray
    ray.init.assert_called_once_with(ignore_reinit_error=True, namespace="lab", address="auto")
    assert jobs._ray_dashboard_url(ray) == "url"
    ray.get_runtime_context.side_effect = RuntimeError
    ray._private.worker.global_worker = None
    assert jobs._ray_dashboard_url(ray) == ""
    ray.get_actor.side_effect = ValueError
    actor = jobs._get_or_create_job_store(ray, cfg)
    options = ray.remote.return_value.options
    assert actor is options.return_value.remote.return_value
    assert options.call_args.kwargs["lifetime"] == "detached"
    runtime = jobs._ray_runtime_env(dict(env={"PYTHONPATH": "local", "MODE": "remote"}), cfg)
    assert "PYTHONPATH" not in runtime["env_vars"]
    assert runtime["working_dir"]


def test_actor_result_and_errors(ray, monkeypatch):
    task = Mock(side_effect=[{"score": 0}, TimeoutError("expired")])
    monkeypatch.setattr(jobs, "call_external_task", task)
    spec = dict(job_id="id", job_dir="work", task_path="demo:run", timeout=42, ray_namespace="lab")
    result = jobs._ray_execute_task(spec, {"a": 1}, "store")
    assert result["result"] == {"score": 0}
    assert task.call_args.kwargs["timeout"] == 42
    failed = jobs._ray_execute_task(spec, {}, "store")
    assert "expired" in failed["error"]
    writes = ray.get_actor.return_value.upsert.remote.call_args_list
    assert [c.args[1]["status"] for c in writes] == ["running", "succeeded", "running", "failed"]


def test_job_process_and_durable_failure(tmp_path, monkeypatch):
    spec = dict(job_dir=str(tmp_path), job_id="id", python="uv run python", cwd=str(tmp_path))
    assert jobs._read_durable_status(spec)["status"] == "unknown"
    run = Mock(side_effect=[NS(returncode=0), OSError("no executable")])
    monkeypatch.setattr(jobs.subprocess, "run", run)
    assert jobs._ray_run_job(spec)["returncode"] == 0
    assert run.call_args.args[0][:5] == ["uv", "run", "--project", str(tmp_path), "python"]
    assert jobs._ray_run_job(spec)["status"] == "failed"
    assert "no executable" in jobs._read_durable_status(spec)["error"]
    exe = tmp_path / "python with spaces"
    exe.touch()
    assert jobs._worker_command(dict(python=str(exe)), tmp_path)[0] == str(exe)
