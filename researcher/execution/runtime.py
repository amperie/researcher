"""One scheduler per controller. Worker slots are GPU UUIDs and a publication slot."""
from concurrent.futures import ThreadPoolExecutor
from researcher.storage import FileStore
from researcher.events import span, environment
from pathlib import Path
import base64
import json
import logging
import math
import os
import subprocess
import sys
import threading
import time
from uuid import uuid4
from .guard import lock

log=logging.getLogger(__name__)
GUARD=Path(__file__).with_name('guard.py')


def ssh(host):
    return ['ssh','-o','BatchMode=yes','-o','ConnectTimeout=6','-o','ServerAliveInterval=5',
            '-o','ServerAliveCountMax=2','-i',os.path.expanduser(host['identity']),host['ssh']]


def discover(host):
    cmd=['nvidia-smi','--query-gpu=uuid,memory.free,memory.total,utilization.gpu',
         '--format=csv,noheader,nounits']
    if 'ssh' in host:
        cmd=ssh(host)+cmd
    output=subprocess.check_output(cmd,text=True,timeout=12,stderr=subprocess.DEVNULL)
    for row in output.splitlines():
        uuid,free,total,load=map(str.strip,row.split(','))
        yield dict(device=uuid,free=int(free),total=int(total),utilization=int(load))


class Scheduler:
    def __init__(self, queue, folder, hosts, adapter):
        self.q,self.folder,self.hosts,self.adapter=queue,folder,hosts,adapter
        self.stop=threading.Event()
        self.pool=ThreadPoolExecutor(max_workers=32)
        self.active={}

    def start(self):
        self.lock=lock(self.folder/'controller.lock')
        try:
            self.q.recover()
            self.thread=threading.Thread(target=self.loop,daemon=True)
            self.thread.start()
        except BaseException:
            self.lock.close()
            self.pool.shutdown()
            raise

    def close(self):
        self.stop.set()
        self.thread.join()
        self.pool.shutdown()
        self.lock.close()

    def slot(self, host, info):
        name=host+'-'+info['device']
        future=self.active.get(name)
        if future and future.done():
            del self.active[name]
            if future.exception():
                log.error('Worker failed: %s',future.exception())
        if name in self.active:return
        self.q.heartbeat(name,dict(**info,job=None))
        j=self.q.claim(name,host,lambda x:self.adapter.accepts(x,host,info),info['device'])
        if j:
            self.active[name]=self.pool.submit(self.execute,j,host,info)

    def loop(self):
        while not self.stop.is_set():
            try:
                self.slot('controller',dict(device='cpu'))
                for name,host in self.hosts.items():
                    try:
                        if host.get('cpu'):
                            self.slot(name,dict(device='cpu'))
                        else:
                            for gpu in discover(host):self.slot(name,gpu)
                    except (OSError,ValueError,subprocess.SubprocessError) as exc:
                        log.warning('%s inventory: %s',name,type(exc).__name__)
            except Exception:
                log.exception('Scheduler tick failed')
            self.stop.wait(getattr(self.adapter,'interval',12))

    def execute(self,j,host,info):
        with span("queue.stage", campaign_id=j["request"].get("campaign_id"),
                  run_id=j["id"], stage=j["stage"], attempt_id=j.get("lease"),
                  worker_id=j.get("worker")) as operation:
            status = self._execute(j,host,info)
            operation.complete(status, attempts=j.get("attempts",0),
                **{target: info[key] for key,target in (("free","worker_free_mib"), ("total","worker_total_mib"), ("utilization","worker_utilization_pct")) if key in info})

    def _execute(self,j,host,info):
        worker=j['worker']
        config=self.hosts.get(host,{})
        stage=j['stage']
        path=self.folder/j['id']
        ok=busy=uncertain=False
        message='interrupted'
        result={}
        try:
            path.mkdir(exist_ok=True)
            command=dict(self.adapter.command(j,info))
            command['env']={**command.get('env',{}),**environment()}
            args=[sys.executable,'-u',str(GUARD)]
            if 'ssh' in config:
                code=base64.b64encode(FileStore.binary(GUARD)).decode()
                args=ssh(config)+[f"""python3 -u -c 'import base64;exec(base64.b64decode("{code}"))'"""]
            timeout=command.pop('timeout',86400)
            if isinstance(timeout, bool) or not isinstance(timeout,(int,float)) or not math.isfinite(timeout) or timeout<=0:
                raise ValueError('Worker timeout must be a positive finite duration')
            deadline=time.monotonic()+timeout
            strict=j['request'].get('recovery_policy')=='reconcile'
            busy_marker='RESEARCHER_BUSY'
            if strict:
                token=uuid4().hex
                command['busy_token']=token
                busy_marker+=' '+token
            logfile=path/(stage+'.log')
            if getattr(self.adapter,'fresh_log',False) and logfile.exists():
                logfile.replace(path/f'{stage}-{time.time_ns()}.log')
            with FileStore.stream(logfile, 'ab') as out:
                start=out.tell()
                with subprocess.Popen(args,stdin=subprocess.PIPE,stdout=out,stderr=subprocess.STDOUT) as p:
                    try:
                        p.stdin.write((json.dumps(dict(command,device=info['device']))+'\n').encode())
                        p.stdin.flush()
                        while p.poll() is None:
                            if self.stop.is_set() or self.q.get(j['id'])['state']=='cancelling':break
                            if time.monotonic()>deadline:
                                message='timeout'
                                break
                            self.q.heartbeat(worker,dict(**info,job=j['id'],stage=stage))
                            p.stdin.write(b'ping\n')
                            p.stdin.flush()
                            try:p.wait(min(3, max(.01, deadline-time.monotonic())))
                            except subprocess.TimeoutExpired:pass
                        else:
                            ok=p.returncode==0
                            message=f'{stage} exit {p.returncode}'
                    finally:
                        try:
                            p.stdin.close()
                        except BrokenPipeError:
                            pass
                        try:
                            p.wait(20)
                        except subprocess.TimeoutExpired:
                            # Guard has its own heartbeat deadline; an SSH
                            # transport exit does not certify remote effects.
                            p.kill()
                            p.wait()
                            ok=False
                            message='guard did not acknowledge shutdown'
                            uncertain=True
            # SSH may disconnect before the host-side guard reports completion.
            # Do not certify cancellation solely from a transport exit.
            if p.returncode not in (0, 75, 125):
                uncertain=True
            if p.returncode==75:
                with FileStore.stream(logfile, 'rb') as source:
                    source.seek(start)
                    busy=source.readline().strip()==busy_marker.encode()
                if strict and not busy:
                    uncertain=True
            if ok:
                result=self.adapter.result(j)
                # Serialization failure is a failed result, not a permanently leased job.
                json.dumps(result, allow_nan=False)
        except Exception as exc:
            log.exception('Execution failed %s',j['id'])
            ok=False
            uncertain=True
            message=type(exc).__name__
        finally:
            if not self.stop.is_set():
                final=self.q.finish(j,ok,message,result,busy=busy,uncertain=uncertain)
                if final.get("recovery_required"):
                    status = "unknown"
                elif final["state"] in ("cancelled", "failed"):
                    status = final["state"]
                elif ok:
                    status = "completed"
                else:
                    status = "blocked" if busy else "retrying" if final["state"] == "queued" else final["state"]
            else:
                status = "interrupted"
            self.q.heartbeat(worker,dict(**info,job=None))
        return status
