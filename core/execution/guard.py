"""Standalone stdlib process guard on each execution host. Input belongs to the controller."""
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


def run():
    config=json.loads(sys.stdin.readline())
    cwd=Path(config['cwd']).expanduser()
    device=config['device']
    folder=Path.home()/'.researcher-execution'
    folder.mkdir(exist_ok=True)
    with lock(folder/(device+'.lock')):
        env={**os.environ,**config['env']}
        if device!='cpu':
            env['CUDA_VISIBLE_DEVICES']=device
        p=subprocess.Popen(config['argv'],cwd=cwd,env=env,stdin=subprocess.DEVNULL,
                           start_new_session=os.name!='nt')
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
                    try:p.wait(8)
                    except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL)
                p.wait()
                return 125
            time.sleep(.3)
        return p.returncode


if __name__=='__main__':
    sys.exit(run())
