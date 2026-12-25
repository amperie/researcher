"""Direct, local Python API. No web server, HTTP client or service token required."""
from contextlib import contextmanager
from dataclasses import dataclass, field
import importlib
import os
from researcher.storage import FileStore
from pathlib import Path
import time
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from .lineage import current_campaign
from .lifecycle import BackendCapabilities, JobObservation, LifecycleState
from .queue import Queue
from .runtime import Scheduler


def home():
    return Path(os.environ.get('RESEARCHER_EXECUTION_HOME',Path.home()/'.researcher-execution'))


class Submit(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id:str=Field(default_factory=lambda:uuid4().hex,pattern=r'^[\w.-]{1,96}$')
    task:str=Field(pattern=r'^[a-z0-9_]{1,64}$')
    mode:Literal['smoke','full']='smoke'
    host:str|None=Field(default=None,min_length=1)
    priority:int=Field(default=0,ge=-100,le=100)
    retries:int=Field(default=1,ge=0,le=3)
    campaign_id:str|None=Field(default=None,pattern=r"^[a-zA-Z0-9_.:-]{1,192}$")
    after:str|None=Field(default=None,pattern=r'^[a-f0-9]{32}$')
    recovery_policy:Literal['legacy','reconcile']|None=None


def public(record):
    return {k:v for k,v in record.items() if k!='lease'}


class JobFailed(RuntimeError):
    def __init__(self,snapshot):
        self.snapshot=snapshot
        super().__init__(f"{snapshot['id']} {snapshot['state']} at {snapshot['stage']}")


@dataclass(frozen=True)
class Job:
    """Persistent reference. Reading properties always fetches the current state."""
    id:str
    _owner:'Researcher'=field(repr=False)

    def status(self)->dict:
        return self._owner.backend.report(self)

    def observe(self) -> JobObservation:
        """Additive normalized lifecycle; status() preserves its v1 wire format."""
        return self._owner.backend.observe(self)

    @property
    def state(self)->str:
        return self.status()['state']

    @property
    def results(self)->dict:
        return self.status()['results']

    def events(self)->list[dict]:
        return self._owner._queue.events(self.id)

    def cancel(self):
        return self._owner.backend.cancel(self)

    def resume(self):
        return self._owner.backend.resume(self)

    def prioritize(self,value:int):
        if type(value) is not int or not -100<=value<=100:
            raise ValueError('Priority must be an integer between -100 and 100')
        self._owner._queue.change(self.id,'priority',value)
        return self

    def wait(self,timeout:float|None=None,*,poll:float=1)->dict:
        """Wait for a terminal state. Timeout leaves the job running."""
        if poll<=0:raise ValueError('poll must be positive')
        deadline=None if timeout is None else time.monotonic()+timeout
        while True:
            snapshot=self.status()
            if JobObservation.from_record(snapshot, status_key="state").state.terminal:return snapshot
            delay=poll if deadline is None else min(poll,deadline-time.monotonic())
            if delay<=0:raise TimeoutError(self.id)
            time.sleep(delay)

    def result(self,timeout:float|None=None)->dict:
        snapshot=self.wait(timeout)
        if JobObservation.from_record(snapshot, status_key="state").state is not LifecycleState.SUCCEEDED:raise JobFailed(snapshot)
        return snapshot['results']


class QueueExecutionBackend:
    """Canonical control facade around the existing durable queue.

    Claim/finish are owned by the scheduler, not by public callers.
    Recovery reattaches to durable evidence. Resume is a separate explicit
    operator replay decision, equivalent to Job.resume().
    """
    capabilities = BackendCapabilities(cancel=True, recover=True, claim=True)

    def __init__(self, owner: 'Researcher'):
        self._owner = owner

    def _id(self, handle: Job) -> str:
        if handle._owner.folder != self._owner.folder:
            raise ValueError("Job belongs to another queue")
        return handle.id

    def submit(self, request: Submit) -> Job:
        return self._owner._submit_request(request)

    def report(self, handle: Job) -> dict:
        return public(self._owner._queue.get(self._id(handle)))

    def observe(self, handle: Job) -> JobObservation:
        return JobObservation.from_record(self.report(handle), status_key="state")

    def cancel(self, handle: Job) -> Job:
        self._owner._queue.change(self._id(handle), 'cancel')
        return handle

    def recover(self, handle: Job) -> Job:
        self._owner._queue.get(self._id(handle))
        return handle

    def resume(self, handle: Job) -> Job:
        self._owner._queue.change(self._id(handle), 'resume')
        return handle


class Researcher:
    """Access one queue by filesystem path. Only one process may own its scheduler."""
    def __init__(self,folder:Path|str|None=None,*,hosts=None,adapter=None):
        self.folder=Path(folder or home()).expanduser().resolve()
        if adapter is None:
            config=FileStore.load(self.folder/'config.json')
            config['execution_home']=str(self.folder)
            hosts=config['hosts']
            if "manifest" in config:
                from researcher.bridge import Remote
                adapter = Remote(self.folder / config["manifest"], "execution.", config)
                adapter.catalog = adapter.catalog()
            else:
                adapter=importlib.import_module(config['adapter']).Adapter(config)
        self.hosts=hosts or {}
        self.adapter=adapter
        self.folder.mkdir(mode=0o700,parents=True,exist_ok=True)
        self._queue=Queue(self.folder/'queue.db')

    @property
    def backend(self) -> QueueExecutionBackend:
        return QueueExecutionBackend(self)

    def tasks(self)->dict:
        from copy import deepcopy
        return deepcopy(self.adapter.catalog)

    def workers(self)->list[dict]:
        return self._queue.workers()

    def jobs(self,limit:int=100)->list[dict]:
        if not 1<=limit<=500:raise ValueError('limit must be 1 to 500')
        return [public(j) for j in self._queue.listing(limit)]

    def job(self,job_id:str)->Job:
        self._queue.get(job_id)
        return Job(job_id,self)

    def submit(self,task:str,*,mode:Literal['smoke','full']='smoke',host:str|None=None,
               priority:int=0,retries:int=1,after:Job|str|None=None,request_id:str|None=None,campaign_id:str|None=None,
               recovery_policy:Literal['legacy','reconcile']|None=None)->Job:
        if isinstance(after,Job):
            if after._owner.folder!=self.folder:raise ValueError('Dependency belongs to another queue')
            after=after.id
        request=Submit(campaign_id=current_campaign() if campaign_id is None else campaign_id,task=task,mode=mode,host=host,priority=priority,retries=retries,after=after,
                       request_id=uuid4().hex if request_id is None else request_id,recovery_policy=recovery_policy)
        return self.submit_request(request)

    def submit_request(self,request:Submit)->Job:
        """Enqueue a validated request from a Python caller or transport."""
        return self.backend.submit(request)

    def _submit_request(self,request:Submit)->Job:
        host,task=request.host,request.task
        if host is not None and host not in self.hosts:raise ValueError('Unknown host')
        if task not in self.adapter.catalog:raise ValueError('Unknown task')
        spec=request.model_dump()
        if not spec['campaign_id']:spec.pop('campaign_id')
        if spec['recovery_policy'] is None:spec.pop('recovery_policy')
        stages=self.adapter.plan(spec)
        if (not isinstance(stages, (list, tuple)) or not stages
                or not all(isinstance(stage, str) and stage.strip() and not any(c in stage for c in "/\\:\0") for stage in stages)
                or len(set(stages)) != len(stages)):
            raise ValueError("Invalid stage plan")
        record=self._queue.submit(spec,stages)
        return Job(record['id'],self)

    @contextmanager
    def scheduler(self):
        """Own the dispatch loop for this block. Do not nest with a running service."""
        scheduler=Scheduler(self._queue,self.folder,self.hosts,self.adapter)
        try:scheduler.start()
        except OSError as e:
            raise RuntimeError('Cannot own this queue. Check controller lock and permissions.') from e
        try:yield self
        finally:scheduler.close()

    def run(self,task:str,*,timeout:float|None=None,**options)->dict:
        """Submit and wait. Requires a scheduler here or in a separate process."""
        return self.submit(task,**options).result(timeout)
