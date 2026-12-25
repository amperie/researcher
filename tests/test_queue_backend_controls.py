"""Durable control parity for the optional queue SDK and scheduler."""
from pathlib import Path
import json
import sys
import time
from unittest.mock import Mock

import pytest

from researcher.execution.lifecycle import ControlledBackend, ExecutionBackend, LifecycleState
from researcher.execution.queue import Conflict, Queue
from researcher.execution.sdk import Researcher, Submit


def owner(tmp_path):
    adapter = Mock()
    adapter.catalog = {"sample": {}}
    adapter.plan.return_value = ["run"]
    adapter.interval = .05
    adapter.accepts.return_value = False
    return Researcher(tmp_path, hosts={}, adapter=adapter)


def test_canonical_queue_backend_preserves_v1_and_control_fences(tmp_path):
    sdk = owner(tmp_path)
    backend = sdk.backend
    assert isinstance(backend, ExecutionBackend)
    assert isinstance(backend, ControlledBackend)
    assert backend.capabilities.claim
    job = backend.submit(Submit(request_id="stable", task="sample"))
    assert backend.submit(Submit(request_id="stable", task="sample")).id == job.id
    assert "recovery_policy" not in backend.report(job)["request"]
    assert "lease" not in backend.report(job)
    claim = sdk._queue.claim("worker", "local", lambda _: True)
    assert backend.observe(job).state is LifecycleState.RUNNING
    backend.cancel(job)
    assert backend.observe(job).state is LifecycleState.CANCELLING
    sdk._queue.finish(claim, True, "late worker result", {"unsafe": "discarded"})
    assert job.state == "cancelled" and not job.results
    assert backend.recover(job).state == "cancelled"
    backend.resume(job)
    assert job.state == "queued"
    with pytest.raises(Conflict):
        sdk._queue.finish(claim, True, "expired", {})


def test_strict_recovery_never_replays_ambiguous_effect(tmp_path):
    sdk = owner(tmp_path)
    job = sdk.submit("sample", retries=3, recovery_policy="reconcile")
    claim = sdk._queue.claim("worker", "local", lambda _: True)
    sdk._queue.finish(claim, False, "lost reply")
    assert job.state == "failed"
    assert job.status()["recovery_required"]
    assert job.observe().reason == "lost reply"
    assert sdk._queue.claim("worker", "local", lambda _: True) is None
    job.resume()
    claim = sdk._queue.claim("worker", "local", lambda _: True)
    assert claim
    sdk._queue.recover()
    assert job.status()["recovery_required"]
    assert job.state == "failed"
    job.resume()
    assert not job.status().get("recovery_required")
    # A restarted controller must not bypass the guard's quarantine period.
    assert sdk._queue.claim("w2", "local", lambda _: True) is None


def test_queue_rejects_foreign_handle(tmp_path):
    a=owner(tmp_path/"one"); b=owner(tmp_path/"two")
    job=a.submit("sample")
    with pytest.raises(ValueError,match="another queue"):
        b.backend.cancel(job)
    assert job.state=="queued"


def test_real_guard_controller_timeout_and_cancellation(tmp_path, monkeypatch):
    from researcher.execution.runtime import Scheduler
    monkeypatch.setenv("HOME", str(tmp_path/"home"))
    (tmp_path/"home").mkdir()
    adapter=Mock()
    adapter.catalog={"sample":{}}
    adapter.plan.return_value=["run"]
    adapter.accepts.side_effect=lambda job,host,info:host=="controller"
    adapter.interval=.05
    adapter.fresh_log=False
    started=tmp_path/"started"
    worker=tmp_path/"worker.py"
    worker.write_text("from pathlib import Path\nimport os,time\nPath("+repr(str(started))+").write_text(str(os.getpid()))\ntime.sleep(20)\n")
    adapter.command.return_value={"cwd":str(tmp_path),"argv":[sys.executable,str(worker)],"env":{},"timeout":1}
    sdk=Researcher(tmp_path/"queue",adapter=adapter)
    job=sdk.submit("sample",retries=0,recovery_policy="reconcile")
    with sdk.scheduler():
        status=job.wait(timeout=15,poll=.05)
    assert status["state"]=="failed" and status["recovery_required"]
    assert started.exists()
    pid=int(started.read_text())
    if sys.platform.startswith("linux"):
        assert not Path(f"/proc/{pid}").exists()
    # Explicit cancel on a second real worker, not a fabricated state transition.
    started.unlink()
    adapter.command.return_value["timeout"]=20
    second=sdk.submit("sample",retries=0)
    with sdk.scheduler():
        deadline=time.monotonic()+8
        while not started.exists() and time.monotonic()<deadline:
            time.sleep(.05)
        assert started.exists()
        second.cancel()
        assert second.wait(timeout=15,poll=.05)["state"]=="cancelled"
    if sys.platform.startswith("linux"):
        assert not Path(f"/proc/{int(started.read_text())}").exists()



def test_unacknowledged_strict_cancel_requires_reconciliation(tmp_path):
    sdk=owner(tmp_path)
    job=sdk.submit("sample",recovery_policy="reconcile")
    claim=sdk._queue.claim("worker","local",lambda _:True)
    job.cancel()
    sdk._queue.finish(claim,False,"disconnected",uncertain=True)
    assert job.state=="failed"
    assert job.status()["recovery_required"]


@pytest.mark.skipif(not sys.platform.startswith("linux"),reason="Linux process restart fixture")
def test_real_controller_kill_and_strict_recovery(tmp_path):
    import os
    import subprocess
    queue=tmp_path/"queue"
    queue.mkdir()
    home=tmp_path/"home";home.mkdir()
    started=tmp_path/"started"
    script=tmp_path/"controller.py"
    script.write_text("""
from pathlib import Path
import sys,time
from researcher.execution.sdk import Researcher
class Adapter:
    catalog={"sample":{}}
    interval=.05
    def plan(self,request):return ["run"]
    def accepts(self,job,host,info):return host=="controller"
    def command(self,job,info):
        return dict(argv=[sys.executable,"-c", "import os,time;from pathlib import Path;Path("+repr(sys.argv[2])+").write_text(str(os.getpid()));time.sleep(60)"],cwd=str(Path(sys.argv[1]).parent),env={},timeout=120)
    def result(self,job):return {}
owner=Researcher(sys.argv[1],adapter=Adapter())
owner.submit("sample",request_id="one",recovery_policy="reconcile")
with owner.scheduler():
    time.sleep(60)
""")
    env={**os.environ,"HOME":str(home),"PYTHONPATH":str(Path(__file__).resolve().parents[1])}
    with subprocess.Popen([sys.executable,str(script),str(queue),str(started)],env=env) as controller:
        try:
            deadline=time.monotonic()+10
            while not started.exists() and time.monotonic()<deadline:
                time.sleep(.05)
            assert started.exists()
            pid=int(started.read_text())
            controller.kill();controller.wait(timeout=5)
            deadline=time.monotonic()+15
            while Path(f"/proc/{pid}").exists() and time.monotonic()<deadline:
                time.sleep(.05)
            assert not Path(f"/proc/{pid}").exists()
            # Reopening/recovering the durable queue invalidates the old claim.
            sdk=owner(queue)
            with sdk.scheduler():
                rows=sdk.jobs()
                assert len(rows)==1 and rows[0]["state"]=="failed"
                assert rows[0]["recovery_required"]
        finally:
            if controller.poll() is None:
                controller.kill();controller.wait(timeout=5)


def test_strict_quarantine_survives_cancel_resume_and_uncertain_busy(tmp_path):
    sdk=owner(tmp_path)
    job=sdk.submit("sample",recovery_policy="reconcile")
    claim=sdk._queue.claim("worker","local",lambda _:True)
    sdk._queue.finish(claim,False,"ambiguous busy",busy=True,uncertain=True)
    assert job.state=="failed" and job.status()["recovery_required"]
    job.resume()
    job.cancel()
    job.resume()
    assert sdk._queue.claim("worker","local",lambda _:True) is None


@pytest.mark.skipif(not sys.platform.startswith("linux"),reason="Linux parent-death signal fixture")
def test_guard_sigkill_never_certifies_strict_cancel(tmp_path,monkeypatch):
    import os,signal
    monkeypatch.setenv("HOME",str(tmp_path/"home"))
    (tmp_path/"home").mkdir()
    adapter=Mock()
    adapter.catalog={"sample":{}}
    adapter.plan.return_value=["run"]
    adapter.interval=.05
    adapter.fresh_log=False
    adapter.accepts.side_effect=lambda job,host,info:host=="controller"
    started=tmp_path/"started"
    worker=tmp_path/"worker.py"
    worker.write_text("from pathlib import Path\nimport os,time\nPath("+repr(str(started))+").write_text(str(os.getpid())+' '+str(os.getppid()))\ntime.sleep(60)\n")
    adapter.command.return_value={"cwd":str(tmp_path),"argv":[sys.executable,str(worker)],"env":{},"timeout":30}
    sdk=Researcher(tmp_path/"queue",adapter=adapter)
    job=sdk.submit("sample",recovery_policy="reconcile")
    with sdk.scheduler():
        deadline=time.monotonic()+8
        while not started.exists() and time.monotonic()<deadline:
            time.sleep(.05)
        assert started.exists()
        pid,guard=map(int,started.read_text().split())
        try:
            job.cancel()
            os.kill(guard,signal.SIGKILL)
            assert job.wait(timeout=15,poll=.05)["recovery_required"]
            assert job.state=="failed"
            def live():
                try:return Path(f"/proc/{pid}/stat").read_text().rsplit(")",1)[1].split()[0]!="Z"
                except FileNotFoundError:return False
            deadline=time.monotonic()+5
            while live() and time.monotonic()<deadline:time.sleep(.05)
            assert not live()
        finally:
            if live():os.kill(pid,signal.SIGKILL)


@pytest.mark.skipif(not sys.platform.startswith("linux"),reason="Linux group cleanup fixture")
def test_guard_kills_descendant_ignoring_term(tmp_path,monkeypatch):
    import os,signal
    monkeypatch.setenv("HOME",str(tmp_path/"home"))
    (tmp_path/"home").mkdir()
    adapter=Mock()
    adapter.catalog={"sample":{}}
    adapter.plan.return_value=["run"]
    adapter.interval=.05
    adapter.fresh_log=False
    adapter.accepts.side_effect=lambda job,host,info:host=="controller"
    started=tmp_path/"started"
    child=tmp_path/"child.py"
    child.write_text("import os,signal,time\nfrom pathlib import Path\nsignal.signal(signal.SIGTERM,signal.SIG_IGN)\nPath("+repr(str(started))+").write_text(str(os.getpid()))\ntime.sleep(60)\n")
    worker=tmp_path/"worker.py"
    worker.write_text("import subprocess,sys,time\nsubprocess.Popen([sys.executable,"+repr(str(child))+"])\ntime.sleep(60)")
    adapter.command.return_value={"cwd":str(tmp_path),"argv":[sys.executable,str(worker)],"env":{},"timeout":30}
    sdk=Researcher(tmp_path/"queue",adapter=adapter)
    job=sdk.submit("sample",recovery_policy="reconcile")
    with sdk.scheduler():
        deadline=time.monotonic()+8
        while not started.exists() and time.monotonic()<deadline:time.sleep(.05)
        assert started.exists()
        pid=int(started.read_text())
        def live():
            try:return Path(f"/proc/{pid}/stat").read_text().rsplit(")",1)[1].split()[0]!="Z"
            except FileNotFoundError:return False
        try:
            job.cancel()
            assert job.wait(timeout=15,poll=.05)["state"]=="cancelled"
            deadline=time.monotonic()+5
            while live() and time.monotonic()<deadline:time.sleep(.05)
            assert not live()
        finally:
            if live():os.kill(pid,signal.SIGKILL)


@pytest.mark.skipif(not sys.platform.startswith("linux"),reason="Linux group ownership fixture")
def test_guard_normal_exit_cleans_owned_descendant_and_preserves_success(tmp_path,monkeypatch):
    import os,signal
    monkeypatch.setenv("HOME",str(tmp_path/"home"))
    (tmp_path/"home").mkdir()
    adapter=Mock()
    adapter.catalog={"sample":{}}
    adapter.plan.return_value=["run"]
    adapter.interval=.05
    adapter.fresh_log=False
    adapter.accepts.side_effect=lambda job,host,info:host=="controller"
    started=tmp_path/"started"
    child=tmp_path/"child.py"
    child.write_text("import os,signal,time\nfrom pathlib import Path\nsignal.signal(signal.SIGTERM,signal.SIG_IGN)\nPath("+repr(str(started))+").write_text(str(os.getpid()))\ntime.sleep(60)\n")
    worker=tmp_path/"worker.py"
    worker.write_text("import subprocess,sys,time\nfrom pathlib import Path\nsubprocess.Popen([sys.executable,"+repr(str(child))+"])\nwhile not Path("+repr(str(started))+").exists():time.sleep(.02)\n")
    adapter.command.return_value={"cwd":str(tmp_path),"argv":[sys.executable,str(worker)],"env":{},"timeout":15}
    adapter.result.return_value={}
    sdk=Researcher(tmp_path/"queue",adapter=adapter)
    job=sdk.submit("sample",recovery_policy="reconcile")
    with sdk.scheduler():
        deadline=time.monotonic()+8
        while not started.exists() and time.monotonic()<deadline:time.sleep(.05)
        assert started.exists()
        pid=int(started.read_text())
        def stat():
            try:return Path(f"/proc/{pid}/stat").read_text().rsplit(")",1)[1].split()
            except (FileNotFoundError,ProcessLookupError):return None
        initial=stat()
        identity=initial[19] if initial else None
        def live():
            value=stat()
            return value is not None and value[19]==identity and value[0]!="Z"
        try:
            assert job.wait(timeout=10,poll=.05)["state"]=="succeeded"
            deadline=time.monotonic()+2
            while live() and time.monotonic()<deadline:time.sleep(.05)
            assert not live()
        finally:
            if live():
                try:os.kill(pid,signal.SIGKILL)
                except ProcessLookupError:pass


@pytest.mark.skipif(not sys.platform.startswith("linux"),reason="Linux nested process group fixture")
def test_managed_provider_nested_in_queue_guard_stays_in_owned_group(tmp_path,monkeypatch):
    import json,os,signal
    monkeypatch.setenv("HOME",str(tmp_path/"home"))
    (tmp_path/"home").mkdir()
    adapter=Mock()
    adapter.catalog={"sample":{}}
    adapter.plan.return_value=["run"]
    adapter.interval=.05
    adapter.fresh_log=False
    adapter.accepts.side_effect=lambda job,host,info:host=="controller"
    started=tmp_path/"started"
    provider=tmp_path/"provider.py"
    provider.write_text("import os,signal,time\nfrom pathlib import Path\nsignal.signal(signal.SIGTERM,signal.SIG_IGN)\n"
        "stat=Path('/proc/self/stat').read_text().rsplit(')',1)[1].split()\n"
        "Path("+repr(str(started))+").write_text(str(os.getpid())+' '+stat[19]+' '+str(os.getpgrp()))\ntime.sleep(60)\n")
    manifest=tmp_path/"provider.json"
    manifest.write_text(json.dumps({"api":"researcher/1","command":["{python}",str(provider)],"methods":["run"],"timeout":30,"process_lifecycle":"managed"}))
    worker=tmp_path/"worker.py"
    parent_group=tmp_path/"parent-group"
    worker.write_text("import os\nfrom pathlib import Path\nfrom researcher import Plugin\n"
        "Path("+repr(str(parent_group))+").write_text(str(os.getpgrp())+' '+os.environ.get('RESEARCHER_MANAGED_PROCESS_GROUP',''))\n"
        "Plugin("+repr(str(manifest))+").call('run')\n")
    adapter.command.return_value={"cwd":str(tmp_path),"argv":[sys.executable,str(worker)],
        "env":{"PYTHONPATH":str(Path(__file__).resolve().parents[1])},"timeout":30}
    sdk=Researcher(tmp_path/"queue",adapter=adapter)
    job=sdk.submit("sample",recovery_policy="reconcile")
    with sdk.scheduler():
        deadline=time.monotonic()+8
        while not started.exists() and time.monotonic()<deadline:time.sleep(.05)
        assert started.exists()
        pid,identity,group=map(int,started.read_text().split())
        def live():
            try:stat=Path(f"/proc/{pid}/stat").read_text().rsplit(")",1)[1].split()
            except (FileNotFoundError,ProcessLookupError):return False
            return int(stat[19])==identity and stat[0]!="Z"
        try:
            assert parent_group.read_text()==f"{group} 1"
            job.cancel()
            assert job.wait(timeout=15,poll=.05)["state"]=="cancelled"
            deadline=time.monotonic()+2
            while live() and time.monotonic()<deadline:time.sleep(.05)
            assert not live()
        finally:
            if live():
                try:os.kill(pid,signal.SIGKILL)
                except ProcessLookupError:pass
