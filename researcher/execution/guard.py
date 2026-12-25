"""Standalone stdlib process guard on each execution host. Input belongs to the controller."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time


def lock(path):
    f = open(path,'a+b')
    if os.name=='nt':
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
    else:
        import fcntl
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
    return f


def idle(device, minimum):
    if os.name!='nt':
        clients=subprocess.check_output(['nvidia-smi','--query-compute-apps=gpu_uuid',
                                         '--format=csv,noheader'],text=True,timeout=10)
        if device in clients.splitlines():return False
    rows=subprocess.check_output(["nvidia-smi","--query-gpu=uuid,memory.free,memory.total,utilization.gpu",
                                  "--format=csv,noheader,nounits"],text=True,timeout=10)
    for row in rows.splitlines():
        uid,free,total,load=map(str.strip,row.split(","))
        if uid==device:
            return int(free)>=minimum and int(total)-int(free)<(1500 if os.name=="nt" else 512) and int(load)<10
    return False


# The guard runs standalone on a worker host. Keep the owning parent from
# reaping its group leader before signalling the group wherever waitid
# supplies a non-reaping exit observation.
_GROUP_WAIT = os.name == 'posix' and all(
    hasattr(os, name) for name in ('waitid', 'P_PID', 'WEXITED', 'WNOHANG', 'WNOWAIT'))


def child_exited(process):
    if _GROUP_WAIT:
        return os.waitid(os.P_PID,process.pid,os.WEXITED|os.WNOHANG|os.WNOWAIT) is not None
    return process.poll() is not None


def signal_owned_group(process, sig):
    # Caller must own the still-unreaped leader; never use a persisted PID.
    try:
        os.killpg(process.pid,sig)
    except ProcessLookupError:
        pass


def reap_completed(process):
    if _GROUP_WAIT:
        # The leader's exit status is already fixed and its PID remains
        # reserved. Remove leftover same-group descendants before wait().
        signal_owned_group(process,signal.SIGKILL)
    return process.wait()


def terminate_tree(process, grace=8):
    """Terminate the owned group before reaping its leader where supported.

    Linux/POSIX waitid(WNOWAIT) retains the leader PID and therefore prevents
    group-ID reuse while we clean up children which ignore SIGTERM. Processes
    that deliberately leave the session are outside this guard's contract.
    """
    if os.name == 'nt':
        subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],check=False)
        try:
            process.wait(grace)
        except subprocess.TimeoutExpired:
            process.kill()
        process.wait()
        return
    signal_owned_group(process,signal.SIGTERM)
    if _GROUP_WAIT:
        deadline=time.monotonic()+grace
        while time.monotonic()<deadline:
            if child_exited(process):
                break
            time.sleep(.1)
        # Never reap before killing the remaining process group.
        signal_owned_group(process,signal.SIGKILL)
    else:
        try:
            process.wait(grace)
        except subprocess.TimeoutExpired:
            signal_owned_group(process,signal.SIGKILL)
    process.wait()


def run():
    config=json.loads(sys.stdin.readline())
    busy_marker="RESEARCHER_BUSY"+(" "+config["busy_token"] if config.get("busy_token") else "")
    cwd=Path(config['cwd']).expanduser()
    device=config['device']
    folder=Path.home()/'.researcher-execution'
    folder.mkdir(exist_ok=True)
    with ExitStack() as stack:
        try:
            for root in [folder,*map(Path,config.get("lock_dirs",[]))]:
                root=root.expanduser()
                root.mkdir(exist_ok=True)
                stack.enter_context(lock(root/(device+'.lock')))
        except (BlockingIOError,PermissionError):
            print(busy_marker,flush=True)
            return 75
        if device!='cpu' and 'idle_mib' in config:
            time.sleep(2)
            if not idle(device,config["idle_mib"]):
                print(busy_marker,flush=True)
                return 75
        env=os.environ.copy()
        if config.get('isolated'):
            for key in ('PYTHONHOME','PYTHONPATH','VIRTUAL_ENV','__PYVENV_LAUNCHER__'):
                env.pop(key,None)
        env.update(config['env'])
        if _GROUP_WAIT:
            # This script runs standalone on remote execution hosts, so keep
            # the marker literal rather than importing the SDK there.
            env["RESEARCHER_MANAGED_PROCESS_GROUP"]="1"
        if device!='cpu':
            env['CUDA_VISIBLE_DEVICES']=device
        elif config.get("cpu_only"):
            env["CUDA_VISIBLE_DEVICES"]=""
        spawn_options={}
        if sys.platform.startswith('linux'):
            # Before creating any threads: prevent a directly launched worker
            # escaping if its host-side guard is killed rather than disconnected.
            import ctypes
            libc=ctypes.CDLL(None,use_errno=True)
            parent=os.getpid()
            def parent_death():
                if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0 or os.getppid() != parent:
                    os._exit(125)
            spawn_options['preexec_fn']=parent_death
        p=subprocess.Popen(config['argv'],cwd=cwd,env=env,stdin=subprocess.DEVNULL,
                           start_new_session=os.name!='nt',creationflags=0x4000 if os.name=='nt' and config.get('isolated') else 0, **spawn_options)
        last=time.monotonic()
        def watch():
            nonlocal last
            for line in sys.stdin:
                if line.strip()!='ping':
                    break
                last=time.monotonic()
            last=0
        threading.Thread(target=watch,daemon=True).start()
        if os.name!='nt':
            signal.signal(signal.SIGHUP,signal.SIG_IGN)
        while not child_exited(p):
            if not last or time.monotonic()-last>25:
                terminate_tree(p)
                return 125
            time.sleep(.3)
        return reap_completed(p)


if __name__=='__main__':
    sys.exit(run())
