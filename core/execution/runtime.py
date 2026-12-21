"""One scheduler per controller. Worker slots are GPU UUIDs and a publication slot."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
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
                        for gpu in discover(host):self.slot(name,gpu)
                    except (OSError,ValueError,subprocess.SubprocessError) as exc:
                        log.warning('%s inventory: %s',name,type(exc).__name__)
            except Exception:
                log.exception('Scheduler tick failed')
            self.stop.wait(12)

    def execute(self,j,host,info):
        worker=j['worker']
        config=self.hosts.get(host,{})
        stage=j['stage']
        path=self.folder/j['id']
        path.mkdir(exist_ok=True)
        ok=False
        message='interrupted'
        result={}
        try:
            command=self.adapter.command(j,info)
            args=ssh(config)+['python3','-u',config['guard']] if 'ssh' in config else [sys.executable,'-u',str(GUARD)]
            deadline=time.monotonic()+command.pop('timeout',86400)
            with (path/(stage+'.log')).open('ab') as out:
                with subprocess.Popen(args,stdin=subprocess.PIPE,stdout=out,stderr=subprocess.STDOUT) as p:
                    try:
                        p.stdin.write((json.dumps(dict(command,device=info['device']))+'\n').encode())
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
            if ok:
                result=self.adapter.result(j)
        except Exception as exc:
            log.exception('Execution failed %s',j['id'])
            ok=False
            message=type(exc).__name__
        finally:
            if not self.stop.is_set():
                self.q.finish(j,ok,message,result)
            self.q.heartbeat(worker,dict(**info,job=None))
