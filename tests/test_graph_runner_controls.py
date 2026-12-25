"""Independent lifecycle regression fixtures for graph-local and Ray runners."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import os
import signal
import sys
import time

import pytest

from core.plugins import execution, job_runner as jobs
from core.plugins.external_tasks import TaskCancelled
from core.plugins.runner_control import JobControl, process_identity
from researcher.execution.lifecycle import ExecutionBackend, LifecycleState, UnsupportedControl


def wait_until(predicate, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(.05)
    raise AssertionError("Timed out waiting for disposable job")




@pytest.fixture
def spec(tmp_path):
    module = tmp_path / "runner_test_provider.py"
    module.write_text(
        "from pathlib import Path\nimport subprocess,sys,time,os\n"
        "def task(payload):\n"
        "    with Path(payload['effects']).open('a') as fh: fh.write('effect\\n')\n"
        "    if payload.get('child'):\n"
        "        child = subprocess.Popen([sys.executable, '-c', 'import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);time.sleep(60)'])\n"
        "        Path(payload['child']).write_text(str(child.pid))\n"
        "    time.sleep(payload.get('sleep', 0))\n"
        "    return {'ok': True}\n"
    )
    return dict(job_id="graph-fixture", job_dir=str(tmp_path / "job"),
                task_path="runner_test_provider.task", python=sys.executable, timeout=5,
                payload={"effects": str(tmp_path / "effects")},
                env={"PYTHONPATH": str(tmp_path)}, pythonpath_entries=[str(tmp_path)])


def test_concurrent_local_submission_and_legacy_worker_fence(spec):
    runner = jobs.LocalProcessRunner()
    assert isinstance(runner, ExecutionBackend)
    spec.pop("job_id")
    spec["payload"]["sleep"] = .2
    with ThreadPoolExecutor(max_workers=4) as pool:
        handles = list(pool.map(lambda _: runner.submit(spec), range(4)))
    assert len({(job["job_id"], job["attempt_id"]) for job in handles}) == 1
    recovered = jobs.LocalProcessRunner().recover(handles[0])
    result = wait_until(lambda: (x if x["status"] in jobs.TERMINAL_STATUSES else None)
                        if (x := runner.report(recovered)) else None)
    assert result["status"] == "succeeded"
    assert execution.read_task_result(result) == {"ok": True}
    with pytest.raises(ValueError, match="fenced"):
        jobs.run_job(spec["job_dir"])
    assert Path(spec["payload"]["effects"]).read_text().splitlines() == ["effect"]
    assert runner.submit(spec)["attempt_id"] == handles[0]["attempt_id"]
    with pytest.raises(ValueError, match="different work"):
        runner.submit({**spec, "payload": {"effects": spec["payload"]["effects"], "sleep": 4}})
    assert runner.observe(result).state is LifecycleState.SUCCEEDED


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux owned process group fixture")
@pytest.mark.parametrize("action", ["cancel", "timeout", "kill_supervisor", "ordinary_exit"])
def test_owned_process_lifecycle(spec, tmp_path, action):
    runner = jobs.LocalProcessRunner()
    marker = tmp_path / "child.pid"
    spec["payload"].update(child=str(marker), sleep=.2 if action == "ordinary_exit" else 30)
    spec["timeout"] = 2 if action == "timeout" else 30
    handle = runner.submit(spec)
    child_pid = wait_until(lambda: int(marker.read_text()) if marker.exists() and marker.read_text() else None)
    child_identity = process_identity(child_pid)
    assert child_identity is not None
    if action == "cancel":
        status = jobs.LocalProcessRunner().cancel(handle)
        assert status["status"] in {"cancelling", "cancelled"}
        expected = "cancelled"
    elif action == "kill_supervisor":
        state = JobControl(spec["job_dir"]).load()
        identity = state["supervisor"]
        assert process_identity(identity["pid"]) == identity
        os.kill(identity["pid"], signal.SIGKILL)
        expected = "unknown"
    else:
        expected = "timed_out" if action == "timeout" else "succeeded"
    wait_until(lambda: runner.report(handle)["status"] == expected)
    wait_until(lambda: process_identity(child_pid) != child_identity)
    assert runner.submit(spec)["attempt_id"] == handle["attempt_id"]
    assert Path(spec["payload"]["effects"]).read_text().splitlines() == ["effect"]


def test_sync_facade_distinguishes_intentional_changed_input(spec):
    profile = {"execution": {"runner": "sync"}}
    first = execution.submit_task(spec, profile, "demo")
    assert execution.observe_task(first, profile, "demo").state is LifecycleState.SUCCEEDED
    assert execution.submit_task(spec, profile, "demo")["attempt_id"] == first["attempt_id"]
    changed = execution.submit_task({**spec, "task_path": "missing"}, profile, "demo")
    assert changed["status"] == "failed"
    assert changed["job_dir"] != first["job_dir"]
    assert execution.recover_task(first, profile, "demo")["status"] == "succeeded"
    with pytest.raises(ValueError, match="without successful completion"):
        execution.read_task_result(changed)


class RemoteAdapter:
    def __init__(self, target):
        self.target = target

    def __getattr__(self, method):
        return SimpleNamespace(remote=getattr(self.target, method))


class FakeRay:
    def __init__(self, store):
        self.actor = RemoteAdapter(store)
        self.submissions = []
        self.options_seen = []
        self.ready = False
        self.fail_dispatch = False

    def get(self, value, **kw):
        return value

    def get_actor(self, *_a, **_kw):
        return self.actor

    def remote(self, fn):
        def options(**kw):
            self.options_seen.append(kw)
            def submit(*args):
                self.submissions.append((fn, args))
                if self.fail_dispatch:
                    raise OSError("response lost")
                return object()
            return SimpleNamespace(remote=submit)
        return SimpleNamespace(options=options)

    def wait(self, refs, timeout=0):
        return (refs, []) if self.ready else ([], refs)


@pytest.fixture
def actor_runtime(monkeypatch):
    store = jobs._ResearchJobStore()
    runtime = FakeRay(store)
    monkeypatch.setitem(sys.modules, "ray", runtime)
    monkeypatch.setattr(jobs, "_ensure_ray", lambda cfg: runtime)
    return store, runtime


def test_managed_ray_claim_cancel_recover(spec, actor_runtime, monkeypatch):
    store, ray = actor_runtime
    runner = jobs.RayRunner()
    handle = runner.submit(spec)
    assert handle["status"] == "submitted"
    assert ray.options_seen[-1]["max_retries"] == 0
    assert runner.submit(spec)["attempt_id"] == handle["attempt_id"]
    assert len(ray.submissions) == 1
    attempt = handle["attempt_id"]
    called = []
    def work(*_a, cancel_requested, **_kw):
        called.append(True)
        wait_until(cancel_requested)
        raise TaskCancelled("worker confirmed process stop")
    monkeypatch.setattr(jobs, "call_external_task", work)
    fn, args = ray.submissions[0]
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(fn, *args)
        wait_until(lambda: runner.report(handle)["status"] == "running")
        assert runner.cancel(handle)["status"] in {"cancelling", "cancelled"}
        assert future.result(timeout=8)["status"] == "cancelled"
    assert runner.recover(handle)["status"] == "cancelled"
    assert store.claim_attempt(attempt) is False
    assert called == [True]


def test_ray_dispatch_uncertainty_and_late_result(spec, actor_runtime):
    store, ray = actor_runtime
    runner = jobs.RayRunner()
    ray.fail_dispatch = True
    handle = runner.submit(spec)
    assert handle["status"] == "unknown"
    assert runner.recover(handle)["status"] == "unknown"
    assert runner.submit(spec)["status"] == "unknown"
    assert len(ray.submissions) == 1
    attempt = handle["attempt_id"]
    # A response can be lost after dispatch; an actor-accepted late result is
    # still authoritative, without a second remote submission.
    assert store.claim_attempt(attempt)
    store.finish_attempt(attempt, "succeeded", None, {"late": True})
    recovered = runner.recover(handle)
    assert recovered["status"] == "succeeded"
    assert execution.read_task_result(recovered) == {"late": True}


def test_ray_unattached_and_lost_worker_are_unknown(spec, actor_runtime):
    store, ray = actor_runtime
    runner = jobs.RayRunner()
    handle = runner.submit(spec)
    attempt = handle["attempt_id"]
    ref = store._refs.pop(attempt)
    store._registered[attempt] -= 10
    assert runner.report(handle)["status"] == "unknown"
    store.attach_attempt(attempt, {"ref": ref})
    ray.ready = True
    assert runner.report(handle)["status"] == "unknown"
    assert not store.claim_attempt(attempt)
    assert runner.submit(spec)["status"] == "unknown"


def test_legacy_active_job_cannot_be_cancelled(tmp_path):
    root = tmp_path / "old"
    root.mkdir()
    jobs._write_json(root / "status.json", {"job_id": "old", "status": "running", "job_dir": str(root), "runner": "local_process"})
    handle = {"job_id": "old", "job_dir": str(root)}
    runner = jobs.LocalProcessRunner()
    assert runner.recover(handle)["status"] == "running"
    with pytest.raises(UnsupportedControl):
        runner.cancel(handle)


def test_sync_crash_after_reservation_cannot_dispatch_again(spec, monkeypatch):
    profile = {"execution": {"runner": "sync"}}
    real = execution._write_json
    def failure(path, payload):
        if path.name == "sync-attempt.json":
            raise OSError("crash after reservation")
        return real(path, payload)
    monkeypatch.setattr(execution, "_write_json", failure)
    with pytest.raises(OSError, match="crash after reservation"):
        execution.submit_task(spec, profile, "demo")
    monkeypatch.setattr(execution, "_write_json", real)
    with pytest.raises(RuntimeError, match="already active or uncertain"):
        execution.submit_task(spec, profile, "demo")
    assert not Path(spec["payload"]["effects"]).exists()
    handle = {"runner": "sync", "job_dir": spec["job_dir"], "job_id": spec["job_id"]}
    assert execution.recover_task(handle, profile, "demo")["status"] == "unknown"


def test_ray_revision_does_not_compare_controller_and_remote_clocks(spec, actor_runtime):
    store, _ = actor_runtime
    runner = jobs.RayRunner()
    handle = runner.submit(spec)
    attempt = handle["attempt_id"]
    assert store.claim_attempt(attempt)
    old_running = store.inspect_attempt(attempt)
    cancelling = store.cancel_attempt(attempt)
    control = JobControl(spec["job_dir"])
    control.sync_remote(attempt, cancelling)
    assert control.sync_remote(attempt, old_running)["record"]["status"] == "cancelling"
    remote = store.finish_attempt(attempt, "succeeded", None, {"ok": True})
    remote["updated_at"] = "2000-01-01T00:00:00+00:00"
    state = control.sync_remote(attempt, remote)
    assert state["record"]["status"] == "succeeded"
    assert execution.read_task_result(state["record"]) == {"ok": True}


@pytest.mark.skipif(sys.platform != "win32", reason="Windows atomic file replacement")
def test_control_read_survives_transient_sharing_violation(tmp_path, monkeypatch):
    from core.plugins.runner_control import JobControl
    from researcher.storage import FileStore

    control = JobControl(tmp_path)
    control.path.write_text('{"attempt_id": "verified"}')
    read = FileStore.load
    calls = []

    def transient(path):
        calls.append(path)
        if len(calls) == 1:
            raise PermissionError("sharing violation")
        return read(path)

    monkeypatch.setattr(FileStore, "load", transient)
    assert control.load() == {"attempt_id": "verified"}
    assert calls == [control.path, control.path]
