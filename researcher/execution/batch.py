"""Execute a provider's trusted job plan in a journal-specific queue."""
import hashlib
import json
from researcher.storage import FileStore
from pathlib import Path
import re
import sys
import time

from .queue import Queue
from .runtime import Scheduler


class Batch:
    interval=1
    fresh_log=True

    def __init__(self, folder, hosts, jobs):
        self.folder,self.hosts,self.jobs=folder,hosts,jobs
        if not jobs or 'controller' in hosts:
            raise ValueError("Empty plan or reserved host")
        for name,j in jobs.items():
            host=hosts[j['host']]
            if not isinstance(host.get('cwd'),str) or not host['cwd']:
                raise ValueError('Working directory required')
            if 'ssh' in host and not host.get('identity'):
                raise ValueError('SSH identity required')
            argv=j['argv']
            if not re.fullmatch('[a-zA-Z0-9_-]+',name) or not isinstance(argv,list) or not argv or not all(isinstance(a,str) and a for a in argv):
                raise ValueError("Invalid job")
            if j.get('device','gpu') not in ('cpu','gpu') or type(j.get('retries',0))!=int or not 0<=j.get('retries',0)<=3:
                raise ValueError("Invalid resource or retries")
            if bool(host.get('cpu'))!=(j.get('device','gpu')=='cpu'):
                raise ValueError("Device mismatch")
            if j.get('recovery_policy', 'legacy') not in ('legacy', 'reconcile'):
                raise ValueError('Invalid job recovery_policy')
            if 'ssh' in host and not host.get('python'):
                raise ValueError("Remote Python required")
            for key in ('timeout','min_free_mib'):
                if type(j.get(key,1))!=int or j.get(key,1)<1:
                    raise ValueError(key)

    def accepts(self,j,host,info):
        if j['host']!=host:return False
        spec=self.jobs[j['request']['task']]
        if info['device']=='cpu':return self.hosts[host].get('cpu',False)
        limit=self.hosts[host].get('idle_limit_mib',512)
        return info['free']>=spec.get('min_free_mib',1) and info['total']-info['free']<limit and info['utilization']<10

    def command(self,j,info):
        host=self.hosts[j['host']]
        spec=self.jobs[j['request']['task']]
        argv=[host.get('python',sys.executable) if a=='{python}' else a for a in spec['argv']]
        return dict(argv=argv,cwd=host['cwd'],env=host.get('env',{}),timeout=spec.get('timeout',86400),
                    idle_mib=spec.get('min_free_mib',1),isolated=True,cpu_only=True,lock_dirs=host.get('lock_dirs',[]))

    def result(self,j):
        path=self.folder/j['id']/'run.log'
        with FileStore.stream(path, 'rb') as f:
            last=None
            for line in f:
                if line.strip():last=line
        obj=json.loads(last or b'{}')
        if not isinstance(obj,dict) or not obj:raise ValueError('Missing worker result')
        json.dumps(obj,allow_nan=False)
        return dict(host=j['host'],device=j.get('device','cpu'),output=obj)

def dispatch(folder,hosts,jobs,*,campaign_id=None):
    batch=Batch(folder,hosts,jobs)
    folder.mkdir(parents=True,exist_ok=True)
    q=Queue(folder/'queue.db')
    key=hashlib.sha256(json.dumps([hosts,jobs],sort_keys=True).encode()).hexdigest()
    ids={}
    for name,j in jobs.items():
        request=dict(task=name,request_id=name,host=j['host'],priority=0,retries=j.get('retries',0),plan=key)
        if campaign_id:request['campaign_id']=campaign_id
        if 'recovery_policy' in j:request['recovery_policy']=j['recovery_policy']
        job=q.submit(request,['run'])
        ids[name]=job['id']
        if job['state']=='failed' and not job.get('recovery_required'):q.change(job['id'],'resume')
    scheduler=Scheduler(q,folder,{j['host']:hosts[j['host']] for j in jobs.values()},batch)
    scheduler.start()
    try:
        while True:
            states={k:q.get(uid) for k,uid in ids.items()}
            if all(j['state'] in ('succeeded','failed','cancelled') for j in states.values()):break
            time.sleep(.5)
    finally:
        scheduler.close()
    failed=[name for name,j in states.items() if j['state']!='succeeded']
    if failed:raise RuntimeError(f"Failed jobs {failed} in {folder}")
    return {k:j['results']['run'] for k,j in states.items()}
