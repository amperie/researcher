"""Real POSIX direct-provider call tests. Every process and file is disposable."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import pytest

from researcher import Plugin
from researcher.contracts import ProviderError

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux child identity fixture")


@pytest.fixture
def provider(tmp_path):
    started=tmp_path/"started"
    child=tmp_path/"child.py"
    child.write_text(
        "import os,signal,time\nfrom pathlib import Path\n"
        "signal.signal(signal.SIGTERM,signal.SIG_IGN)\n"
        "stat=Path('/proc/self/stat').read_text().rsplit(')',1)[1].split()\n"
        f"Path({str(started)!r}).write_text(str(os.getpid())+' '+stat[19])\n"
        "time.sleep(60)\n"
    )
    worker=tmp_path/"worker.py"
    worker.write_text(
        "import json,subprocess,sys,time\nfrom pathlib import Path\n"
        "request=json.load(sys.stdin)\n"
        "mode=request['params']['mode']\n"
        f"subprocess.Popen([sys.executable,{str(child)!r}],**({{'stdin':subprocess.DEVNULL,'stdout':subprocess.DEVNULL,'stderr':subprocess.DEVNULL}} if mode=='background' else {{}}))\n"
        f"while not Path({str(started)!r}).exists():time.sleep(.01)\n"
        "if mode=='hang':\n"
        "    print('working',file=sys.stderr,flush=True)\n"
        "    time.sleep(60)\n"
        "if mode=='fail':sys.exit(17)\n"
        "print(json.dumps({'api':'researcher/1','result':request['params']['value']}),flush=True)\n"
    )
    manifest=tmp_path/"provider.json"
    manifest.write_text(json.dumps({"api":"researcher/1","command":["{python}",str(worker)],
                                     "methods":["invoke"],"timeout":2,"process_lifecycle":"managed"}))
    def live():
        if not started.exists():
            return False
        pid,identity=started.read_text().split()
        try:stat=Path(f"/proc/{pid}/stat").read_text().rsplit(")",1)[1].split()
        except (FileNotFoundError,ProcessLookupError):return False
        return stat[19]==identity and stat[0]!="Z"
    def stopped():
        deadline=time.monotonic()+2
        while live() and time.monotonic()<deadline:time.sleep(.02)
        assert started.exists()
        assert not live()
    try:
        yield Plugin(manifest),stopped,live,manifest
    finally:
        # Even on a pre-fix regression failure, don't leak the fixture.
        if live():
            try:os.kill(int(started.read_text().split()[0]),signal.SIGKILL)
            except ProcessLookupError:pass


def test_normal_direct_provider_exit_cleans_owned_child(provider):
    plugin,stopped,_,_=provider
    value={"unicode":"ψ","lines":"a\nb"}
    assert plugin.call("invoke",mode="ok",value=value)==value
    stopped()


def test_direct_provider_timeout_preserves_exception_and_removes_child(provider):
    plugin,stopped,_,_=provider
    with pytest.raises(subprocess.TimeoutExpired) as failure:
        plugin.call("invoke",mode="hang",value={})
    assert failure.value.timeout==plugin.timeout
    assert b"working" in failure.value.stderr
    stopped()


def test_failed_direct_provider_exit_preserves_original_code(provider):
    plugin,stopped,_,_=provider
    with pytest.raises(ProviderError,match="exited with 17"):
        plugin.call("invoke",mode="fail",value=None)
    stopped()


def test_legacy_direct_can_intentionally_launch_background_child(provider):
    _,_,live,manifest=provider
    spec=json.loads(manifest.read_text())
    spec.pop("process_lifecycle")
    manifest.write_text(json.dumps(spec))
    legacy=Plugin(manifest)
    assert legacy.manifest.process_lifecycle=="legacy"
    assert legacy.call("invoke",mode="background",value={"job":"submitted"})=={"job":"submitted"}
    assert live()


def test_managed_provider_manifest_strict_opt_in(provider):
    from researcher import validate_provider
    from researcher.contracts import ContractError, schema
    _,_,_,manifest=provider
    assert validate_provider(manifest).process_lifecycle=="managed"
    assert "managed" in schema("provider-v1")["properties"]["process_lifecycle"]["enum"]
    spec=json.loads(manifest.read_text())
    spec["process_lifecycle"]="typo"
    manifest.write_text(json.dumps(spec))
    assert Plugin(manifest).manifest.process_lifecycle=="legacy"
    with pytest.raises(ContractError,match="process_lifecycle"):
        validate_provider(manifest)


def test_managed_direct_never_signals_unverifiable_group(monkeypatch,tmp_path):
    from unittest.mock import Mock
    from researcher import _provider_process as processes
    proc=Mock(pid=1234,returncode=None)
    monkeypatch.setattr(processes.subprocess,"Popen",Mock(return_value=proc))
    monkeypatch.setattr(processes.os,"waitid",Mock(side_effect=ChildProcessError("reaped elsewhere")))
    kill=Mock()
    monkeypatch.setattr(processes.os,"killpg",kill)
    with pytest.raises(ChildProcessError):
        processes.run_provider(["unlaunched"],cwd=tmp_path,request="{}",timeout=1,env={})
    kill.assert_not_called()


def test_managed_provider_inside_owned_group_uses_legacy_transport(monkeypatch,tmp_path):
    from unittest.mock import Mock
    from researcher import _provider_process as processes
    run=Mock()
    monkeypatch.setattr(processes.subprocess,"run",run)
    env={processes.MANAGED_GROUP_ENV:"1"}
    assert processes.run_provider(["demo"],cwd=tmp_path,request="{}",timeout=1,env=env) is run.return_value
    run.assert_called_once_with(["demo"],cwd=tmp_path,input="{}",capture_output=True,encoding="utf-8",timeout=1,env=env)
