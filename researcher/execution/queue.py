"""Durable, single-controller queue. All transitions serialize in SQLite."""
from contextlib import contextmanager
from pathlib import Path
import json
import sqlite3
import time
from uuid import uuid4


class Conflict(ValueError):
    pass


class QueueReader:
    """Read a configured queue without starting a scheduler or creating tables."""

    def __init__(self, path):
        self.path = Path(path).resolve()

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=5)
        try:
            db.execute("BEGIN")
            yield db
        finally:
            db.close()

    @staticmethod
    def read(db, job):
        row = db.execute("SELECT data FROM jobs WHERE id=?", (job,)).fetchone()
        if not row:
            raise KeyError(job)
        return json.loads(row[0])

    @classmethod
    def dependency(cls, db, j):
        parent = j['request'].get('after')
        if not parent:
            return {}
        seen = {j['id']}
        immediate = parent
        while parent:
            if parent in seen:
                return dict(dependency_status='blocked', blocked_by=parent, blocked_reason='dependency cycle')
            seen.add(parent)
            try:
                prerequisite = cls.read(db, parent)
            except KeyError:
                return dict(dependency_status='blocked', blocked_by=parent, blocked_reason='missing prerequisite')
            state = prerequisite['state']
            if state == 'succeeded':
                return dict(dependency_status='ready' if parent == immediate else 'waiting')
            if state in ('failed', 'cancelled'):
                return dict(dependency_status='blocked', blocked_by=parent, blocked_reason=f'prerequisite {state}: {parent}')
            parent = prerequisite['request'].get('after')
        return dict(dependency_status='waiting')

    @classmethod
    def projected(cls, db, j):
        return {**j, **cls.dependency(db, j)} if j['state'] == 'queued' else j

    def get(self, job):
        with self.transaction() as db:
            return self.projected(db, self.read(db, job))

    def listing(self, limit=100):
        with self.transaction() as db:
            return [self.projected(db, json.loads(r[0])) for r in db.execute(
                "SELECT data FROM jobs ORDER BY created DESC LIMIT ?", (limit,))]

    def events(self, job):
        with self.transaction() as db:
            self.read(db,job)
            return [dict(at=t, **json.loads(d)) for t,d in db.execute(
                "SELECT at,data FROM events WHERE job=? ORDER BY id", (job,))]

    def workers(self):
        with self.transaction() as db:
            return [dict(name=n,seen=t,online=time.time()-t<60,**json.loads(d))
                    for n,t,d in db.execute("SELECT * FROM workers")]


class Queue(QueueReader):
    def __init__(self, path):
        self.path = Path(path).resolve()
        with self.transaction() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, request_id TEXT UNIQUE,
                    state TEXT, priority INTEGER, created REAL, data TEXT);
                CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, job TEXT, at REAL, data TEXT);
                CREATE INDEX IF NOT EXISTS job_events ON events(job,id);
                CREATE TABLE IF NOT EXISTS workers(name TEXT PRIMARY KEY, at REAL, data TEXT);
            """)

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        finally:
            db.close()

    @staticmethod
    def write(db, j, message):
        j['updated'] = time.time()
        db.execute("UPDATE jobs SET state=?,priority=?,data=? WHERE id=?",
                   (j['state'], j['priority'], json.dumps(j), j['id']))
        event = dict(state=j['state'], stage=j['stage'], message=message, worker=j['worker'])
        db.execute("INSERT INTO events(job,at,data) VALUES(?,?,?)", (j['id'], j['updated'], json.dumps(event)))
        return j

    def submit(self, request, stages):
        with self.transaction() as db:
            if request.get('after'):
                parent=self.read(db,request['after'])['request'].get('campaign_id')
                if parent and not request.get('campaign_id'):
                    request={**request,'campaign_id':parent}
            row = db.execute("SELECT data FROM jobs WHERE request_id=?", (request['request_id'],)).fetchone()
            if row:
                old = json.loads(row[0])
                if old['request'] != request:
                    raise Conflict("request_id reused with different parameters")
                return old
            job = uuid4().hex
            created = time.time()
            db.execute("INSERT INTO jobs(id,request_id,created) VALUES(?,?,?)", (job,request['request_id'],created))
            j = dict(id=job, request=request, state='queued', priority=request['priority'],
                     created=created, stages=stages, stage=stages[0], host=request.get('host'),
                     attempts=0, worker=None, lease=None, ready=0, results={})
            return self.write(db,j,'submitted')

    def change(self, job, action, priority=None):
        with self.transaction() as db:
            j = self.read(db,job)
            state = j['state']
            if action=='cancel' and state in ('queued','running','cancelling'):
                j['state'] = 'cancelled' if state=='queued' else 'cancelling'
            elif action=='resume' and state in ('failed','cancelled'):
                j.update(state='queued', ready=max(0, j.get('recovery_not_before', 0)), attempts=0)
                j.pop('recovery_required', None)
                j.pop('recovery_reason', None)
            elif action=='priority' and state=='queued' and priority is not None:
                j['priority'] = priority
            else:
                raise Conflict(f'Cannot {action} a {state} job')
            return self.write(db,j,action)

    def heartbeat(self, name, info):
        with self.transaction() as db:
            db.execute("INSERT OR REPLACE INTO workers VALUES(?,?,?)",(name,time.time(),json.dumps(info)))

    @staticmethod
    def worker_busy(db, worker):
        return db.execute("SELECT 1 FROM jobs WHERE state IN ('running','cancelling') AND json_extract(data,'$.worker')=?", (worker,)).fetchone()

    def claim(self, worker, host, accepts, device=None):
        # Snapshot candidates without holding a write lock during a provider call.
        with QueueReader.transaction(self) as db:
            if self.worker_busy(db, worker):
                return
            candidates = [raw for (raw,) in db.execute(
                "SELECT data FROM jobs WHERE state='queued' ORDER BY priority DESC,created")
                if (j := json.loads(raw))['ready'] <= time.time()
                and self.dependency(db, j).get('dependency_status') not in ('waiting', 'blocked')]
        for raw in candidates:
            j = json.loads(raw)
            job_id = j['id']
            if not accepts(j):
                continue
            # Compare-and-set the exact candidate, including priority/request,
            # and recheck dependencies and worker ownership under the lock.
            with self.transaction() as db:
                if self.worker_busy(db, worker):
                    return
                current = db.execute("SELECT data FROM jobs WHERE id=?", (job_id,)).fetchone()
                if not current or current[0] != raw:
                    continue
                j = json.loads(raw)
                if j['state'] != 'queued' or j['ready'] > time.time() or self.dependency(db, j).get('dependency_status') in ('waiting', 'blocked'):
                    continue
                if device and device != 'cpu':
                    j['device'] = device
                j.pop('recovery_not_before', None)
                j.update(state='running', worker=worker, lease=uuid4().hex, host=j['host'] or host,
                         attempts=j['attempts']+1)
                return self.write(db,j,'claimed')

    def finish(self, claim, ok, message, result=None, *, busy=False, uncertain=False):
        with self.transaction() as db:
            j = self.read(db,claim['id'])
            if not j['lease'] or j['lease']!=claim['lease']:
                raise Conflict('Expired claim')
            if j['state']=='cancelling':
                if uncertain and j['request'].get('recovery_policy') == 'reconcile':
                    j.update(state='failed', recovery_required=True, recovery_reason=message)
                else:
                    j['state']='cancelled'
            elif busy and not (uncertain and j['request'].get('recovery_policy') == 'reconcile'):
                j.update(state='queued',ready=time.time()+5,attempts=j['attempts']-1,host=j['request'].get('host'))
                j.pop('device',None)
            elif ok:
                j['results'][j['stage']]=result or {}
                idx=j['stages'].index(j['stage'])+1
                if idx==len(j['stages']):
                    j['state']='succeeded'
                else:
                    j.update(stage=j['stages'][idx], state='queued', attempts=0, ready=0)
            elif j['request'].get('recovery_policy') == 'reconcile':
                # A failed or interrupted command can already have made an
                # external change. Never infer that replay is safe.
                j.update(state='failed', recovery_required=True, recovery_reason=message)
            elif j['attempts']<=j['request']['retries']:
                j.update(state='queued',ready=time.time()+30*j['attempts'])
            else:
                j['state']='failed'
            if j.get('recovery_required') and uncertain:
                j['recovery_not_before']=time.time()+45
            j.update(lease=None,worker=None)
            return self.write(db,j,message)

    def recover(self):
        # Called only after acquiring the exclusive controller lock.
        with self.transaction() as db:
            for (raw,) in db.execute("SELECT data FROM jobs WHERE state IN ('running','cancelling')").fetchall():
                j=json.loads(raw)
                if j['request'].get('recovery_policy') == 'reconcile':
                    j.update(state='failed', recovery_required=True,
                             recovery_reason='controller restarted with an unresolved execution',
                             lease=None, worker=None, ready=time.time()+45)
                    j['recovery_not_before']=j['ready']
                    self.write(db,j,'controller restarted; reconcile external effects before resume')
                else:
                    j.update(state='cancelled' if j['state']=='cancelling' else 'queued',
                             lease=None,worker=None,ready=time.time()+45)
                    self.write(db,j,'controller restarted; keep finished stages')
