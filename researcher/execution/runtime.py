"""One scheduler per controller. Worker slots are GPU UUIDs and a publication slot."""
from concurrent.futures import ThreadPoolExecutor
from researcher.storage import FileStore
from pathlib import Path
import base64
import json
import logging
import os
import subprocess
import sys
import threading
import time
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
        self.q.recover()
        self.thread=threading.Thread(target=self.loop,daemon=True)
        self.thread.start()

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
        worker=j['worker']
        config=self.hosts.get(host,{})
        stage=j['stage']
        path=self.folder/j['id']
        ok=busy=False
        message='interrupted'
        result={}
        try:
            path.mkdir(exist_ok=True)
            command=self.adapter.command(j,info)
            if j['request'].get('campaign_id'):
                command['env']={**command.get('env',{}),'RESEARCHER_CAMPAIGN_ID':j['request']['campaign_id']}
            args=[sys.executable,'-u',str(GUARD)]
            if 'ssh' in config:
                code=base64.b64encode(FileStore.binary(GUARD)).decode()
                args=ssh(config)+[f"""python3 -u -c 'import base64;exec(base64.b64decode("{code}"))'"""]
            deadline=time.monotonic()+command.pop('timeout',86400)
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
                            try:p.wait(3)
                            except subprocess.TimeoutExpired:pass
                        else:
                            ok=p.returncode==0
                            message=f'{stage} exit {p.returncode}'
                    finally:
                        p.stdin.close()
                        try:p.wait(20)
                        except subprocess.TimeoutExpired:p.kill()
            if p.returncode==75:
                with FileStore.stream(logfile, 'rb') as source:
                    source.seek(start)
                    busy=source.readline().strip()==b'RESEARCHER_BUSY'
            if ok:
                result=self.adapter.result(j)
        except Exception as exc:
            log.exception('Execution failed %s',j['id'])
            ok=False
            message=type(exc).__name__
        finally:
            if not self.stop.is_set():
                self.q.finish(j,ok,message,result,busy=busy)
            self.q.heartbeat(worker,dict(**info,job=None))
