"""Stdlib client for scripts and external automation."""
import json
import os
from researcher.storage import FileStore
from pathlib import Path
from urllib.request import Request, urlopen
from uuid import uuid4


class Client:
    def __init__(self, url='http://127.0.0.1:8092', token=None):
        folder=Path(os.getenv('RESEARCHER_EXECUTION_HOME',Path.home()/'.researcher-execution'))
        self.token=token or FileStore.text(folder/'token').strip()
        self.url=url.rstrip('/')+'/v1/'

    def request(self, path, body=None):
        req=Request(self.url+path,data=json.dumps(body).encode() if body is not None else None,
                    headers={'Authorization':'Bearer '+self.token,'Content-Type':'application/json'})
        with urlopen(req,timeout=15) as response:return json.load(response)

    def submit(self, task, **options):
        options.setdefault('request_id',uuid4().hex)
        return self.request('jobs',dict(task=task,**options))

    def control(self, job, action, priority=None):
        query='' if priority is None else '?priority='+str(int(priority))
        return self.request(f'jobs/{job}/{action}'+query,{})


def main():
    import argparse
    p=argparse.ArgumentParser(description='Control the local execution service')
    p.add_argument('action',choices=['tasks','workers','jobs','submit','show','events','cancel','resume','priority'])
    p.add_argument('target',nargs='?',help='task name or job ID')
    p.add_argument('--mode',choices=['smoke','full'],default='smoke')
    p.add_argument('--host')
    p.add_argument('--priority',type=int,default=0)
    p.add_argument('--after')
    p.add_argument('--request-id',default=uuid4().hex)
    a=p.parse_args()
    c=Client()
    if a.action in ('tasks','workers','jobs'):
        result=c.request(a.action)
    elif a.target is None:p.error('missing target')
    elif a.action=='submit':
        result=c.submit(a.target,mode=a.mode,host=a.host,priority=a.priority,
                        after=a.after,request_id=a.request_id)
    elif a.action in ('show','events'):
        result=c.request('jobs/'+a.target+('/events' if a.action=='events' else ''))
    else:
        result=c.control(a.target,a.action,a.priority if a.action=='priority' else None)
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
