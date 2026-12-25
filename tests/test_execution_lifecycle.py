import io
import json
import os
import sys
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from researcher.execution import guard, runtime, sdk, transfer
from researcher.storage import FileStore


def test_job_lifecycle(monkeypatch, tmp_path):
    plugin = Mock()
    monkeypatch.setitem(sys.modules, "demo_plugin", plugin)
    (tmp_path / "config.json").write_text('{"hosts": {}, "adapter": "demo_plugin"}')
    owner = sdk.Researcher(tmp_path)
    assert plugin.Adapter.call_args.args[0]["execution_home"] == str(tmp_path.resolve())
    scheduler = Mock()
    monkeypatch.setattr(sdk, "Scheduler", lambda *_: scheduler)
    with owner.scheduler() as service:
        assert service is owner
    scheduler.close.assert_called_once()
    scheduler.start.side_effect = PermissionError
    with pytest.raises(RuntimeError, match="lock"), owner.scheduler():
        pass
    owner._queue = Mock()
    job = sdk.Job("id", owner)
    record = dict(id="id", state="running", stage="compute", results={"value": 1}, lease="private")
    owner._queue.get.return_value = record
    assert job.state == "running" and "lease" not in job.status()
    with pytest.raises(TimeoutError):
        job.wait(timeout=0)
    with pytest.raises(ValueError):
        job.wait(poll=0)
    for priority in (101, True, -101):
        with pytest.raises(ValueError):
            job.prioritize(priority)
    owner._queue.change.assert_not_called()
    record["state"] = "failed"
    with pytest.raises(sdk.JobFailed) as failure:
        job.result()
    assert failure.value.snapshot["stage"] == "compute"
    record["state"] = "succeeded"
    owner.submit = Mock(return_value=job)
    assert owner.run("sample", timeout=1) == job.results == {"value": 1}


def test_gpu_discovery_and_reservation(monkeypatch, tmp_path):
    rows = "other,1,8192,99\ngpu,8100,8192,0"
    output = Mock(return_value=rows)
    monkeypatch.setattr(subprocess, "check_output", output)
    devices = list(runtime.discover(dict(ssh="server", identity="key")))
    assert devices[1]["free"] == 8100 and output.call_args.args[0][0] == "ssh"
    assert guard.idle("gpu", 8000)
    assert not guard.idle("gpu", 8192)
    assert not guard.idle("missing", 1)
    if os.name != "nt":
        output.return_value = "gpu"
        assert not guard.idle("gpu", 1)
    queue = Mock()
    scheduler = runtime.Scheduler(queue, tmp_path, {}, Mock())
    scheduler.pool.shutdown()
    scheduler.pool = Mock()
    future = scheduler.pool.submit.return_value
    future.done.return_value = False
    for _ in range(2):
        scheduler.slot("host", devices[1])
    queue.claim.assert_called_once()
    future.done.return_value = True
    future.exception.return_value = RuntimeError("offline")
    queue.claim.return_value = None
    scheduler.slot("host", devices[1])
    assert not scheduler.active


def test_busy_worker_and_lost_heartbeat(tmp_path, monkeypatch):
    config = dict(cwd=str(tmp_path), device="gpu", idle_mib=100, env={}, argv=["demo"], isolated=True)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(guard.time, "sleep", Mock())
    monkeypatch.setattr(guard, "idle", Mock(side_effect=[False, True]))
    monkeypatch.setattr(guard.signal, "signal", Mock())
    monkeypatch.setattr(guard.threading, "Thread", lambda target, **kw: Mock(start=target))
    monkeypatch.setattr(subprocess, "Popen", Mock())
    monkeypatch.setattr(subprocess, "run", Mock())
    monkeypatch.setattr(os, "killpg", Mock(), raising=False)
    proc = subprocess.Popen.return_value
    proc.poll.return_value = None
    proc.pid = 123
    if os.name != "nt" and hasattr(os,"waitid") and hasattr(os,"WNOWAIT"):
        monkeypatch.setattr(os,"waitid",Mock(side_effect=[None, object()]))
        proc.wait.return_value = 1
    else:
        proc.wait.side_effect = [subprocess.TimeoutExpired("demo", 8), 1]

    def run():
        monkeypatch.setattr(guard.sys, "stdin", io.StringIO(json.dumps(config) + "\nping\nstop\n"))
        return guard.run()

    assert run() == 75
    subprocess.Popen.assert_not_called()
    assert run() == 125
    assert subprocess.Popen.call_args.kwargs["env"]["CUDA_VISIBLE_DEVICES"] == "gpu"
    if os.name == "nt":
        proc.kill.assert_called_once()
    else:
        assert os.killpg.call_count == 2


def test_staged_results(tmp_path, monkeypatch):
    target = tmp_path / "results"
    host = dict(ssh="server", cwd="work", identity="key")

    def copy(cmd, **kw):
        if "missing" in cmd[-2]:
            raise subprocess.CalledProcessError(1, cmd)
        (Path(cmd[-1]) / "data").write_text("done")

    monkeypatch.setattr(subprocess, "run", copy)
    with pytest.raises(subprocess.CalledProcessError):
        transfer.retrieve(host, "run", target, ["logs/data", "missing"])
    assert not (target / "logs/data").exists()
    with pytest.raises(ValueError):
        transfer.retrieve(host, "run", target, ["../data"])
    transfer.retrieve(host, "run", target, ["logs/data"])
    assert FileStore.tail(target / "logs/data", 3) == "one"
    FileStore.append_result(target, {"accuracy": 0})
    assert FileStore.load(target / "results.jsonl") == {"accuracy": 0}
    token = FileStore.service_token(target)
    assert token and token == FileStore.service_token(target)
