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


def run():
    config=json.loads(sys.stdin.readline())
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
            print("RESEARCHER_BUSY",flush=True)
            return 75
        if device!='cpu' and 'idle_mib' in config:
            time.sleep(2)
            if not idle(device,config["idle_mib"]):
                print("RESEARCHER_BUSY",flush=True)
                return 75
        env=os.environ.copy()
        if config.get('isolated'):
            for key in ('PYTHONHOME','PYTHONPATH','VIRTUAL_ENV','__PYVENV_LAUNCHER__'):
                env.pop(key,None)
        env.update(config['env'])
        if device!='cpu':
            env['CUDA_VISIBLE_DEVICES']=device
        elif config.get("cpu_only"):
            env["CUDA_VISIBLE_DEVICES"]=""
        p=subprocess.Popen(config['argv'],cwd=cwd,env=env,stdin=subprocess.DEVNULL,
                           start_new_session=os.name!='nt',creationflags=0x4000 if os.name=='nt' and config.get('isolated') else 0)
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
        while p.poll() is None:
            if not last or time.monotonic()-last>25:
                if os.name=='nt':
                    subprocess.run(['taskkill','/PID',str(p.pid),'/T','/F'],check=False)
                else:
                    os.killpg(p.pid,signal.SIGTERM)
                try:
                    p.wait(8)
                except subprocess.TimeoutExpired:
                    if os.name=='nt':
                        p.kill()
                    else:
                        os.killpg(p.pid,signal.SIGKILL)
                p.wait()
                return 125
            time.sleep(.3)
        return p.returncode


if __name__=='__main__':
    sys.exit(run())
