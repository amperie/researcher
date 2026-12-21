import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path


def encode(data):
    return json.dumps(data, sort_keys=True, allow_nan=False)


class Plugin:
    """Explicitly trusted local executable. No module discovery or shell."""
    def __init__(self, manifest):
        path = Path(manifest).resolve(strict=True)
        self.root = path.parent
        self.spec = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(self.spec, dict):
            raise ValueError("Manifest must be an object")
        cmd = self.spec.get("command")
        methods = self.spec.get("methods")
        if self.spec.get("api") != "researcher/1":
            raise ValueError("Unsupported provider API")
        if not isinstance(cmd, list) or not cmd or not all(isinstance(x, str) and x for x in cmd):
            raise ValueError("Invalid provider command")
        if not isinstance(methods, list) or not methods or not all(isinstance(x, str) and x for x in methods):
            raise ValueError("Missing provider methods")
        self.command = [sys.executable if x == "{python}" else x for x in cmd]
        if len(set(methods)) != len(methods):
            raise ValueError("Duplicate method")
        self.methods = frozenset(methods)
        self.timeout = self.spec.get("timeout", 120)
        if type(self.timeout) is not int or self.timeout <= 0:
            raise ValueError("Invalid timeout")

    def call(self, method, **params):
        if method not in self.methods:
            raise ValueError(f"Unknown method {method}")
        request = dict(api="researcher/1", method=method, params=params)
        from .execution.lineage import current_campaign
        env = {**os.environ, "PYTHONIOENCODING":"utf-8"}
        if campaign_id := current_campaign():
            env["RESEARCHER_CAMPAIGN_ID"] = campaign_id
        result = subprocess.run(self.command, cwd=self.root, input=encode(request),
                                capture_output=True, encoding="utf-8", timeout=self.timeout,
                                env=env)
        if result.returncode:
            raise RuntimeError(f"{method} exited with {result.returncode}")
        reply = json.loads(result.stdout)
        if not isinstance(reply, dict) or reply.get("api") != request["api"] or "error" in reply or "result" not in reply:
            raise RuntimeError(f"{method} failed: {str(reply)[:500]}")
        encode(reply)
        return reply["result"]


def run(campaign, db, *, limit=None):
    """Execute or resume a trusted campaign. Each step returns a JSON state patch."""
    path = Path(campaign).resolve(strict=True)
    spec = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(spec, dict) or not isinstance(spec.get("initial", {}), dict):
        raise ValueError("Invalid campaign state")
    providers = {k: Plugin(path.parent / v) for k, v in spec["providers"].items()}
    steps = spec["steps"]
    if spec.get("api") != "researcher/1" or not isinstance(steps, list) or not steps:
        raise ValueError("Invalid campaign")
    hosts=json.loads((path.parent/spec['hosts']).read_bytes()) if 'hosts' in spec else {}
    for step in steps:
        if 'reduce' in step and (not hosts or step['reduce'] not in providers[step['provider']].methods):
            raise ValueError('Missing hosts or reducer')
        if step["method"] not in providers[step["provider"]].methods:
            raise ValueError("Unavailable campaign method")
    key = hashlib.sha256(encode([spec, *([hosts] if hosts else []), {k: [str(p.root), p.spec] for k,p in providers.items()}]).encode()).hexdigest()
    from .storage import runtime_path
    target = runtime_path(db)
    if target.resolve() != Path(db).resolve() and Path(db).is_file():
        raise RuntimeError("Existing journal pending migration. Finish migration before resuming.")
    db = target
    Path(db).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db, timeout=5, isolation_level=None)
    try:
        con.execute("CREATE TABLE IF NOT EXISTS evidence (step INTEGER PRIMARY KEY, campaign TEXT, state TEXT)")
        extra={}
        if hosts:
            con.execute("CREATE TABLE IF NOT EXISTS identity (id INTEGER PRIMARY KEY, run TEXT)")
            con.execute("INSERT OR IGNORE INTO identity VALUES (1,lower(hex(randomblob(16))))")
            extra['run_id']=con.execute("SELECT run FROM identity WHERE id=1").fetchone()[0]
        while True:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute("SELECT step,campaign,state FROM evidence ORDER BY step DESC LIMIT 1").fetchone()
            if row and row[1] != key:
                raise ValueError("Checkpoint belongs to a different campaign")
            i, state = (row[0], json.loads(row[2])) if row else (0, spec.get("initial", {}))
            if i == len(steps) or (limit is not None and i >= limit):
                return state
            step = steps[i]
            state = dict(state)
            state.pop("_view", None)
            patch = providers[step["provider"]].call(step["method"], state=state,
                config=step.get("config", {}), step=i, campaign=key,**extra)
            if 'reduce' in step:
                from .execution.batch import dispatch
                folder=Path(str(db)+'.jobs')/extra['run_id']/str(i)
                outputs=dispatch(folder,hosts,patch['jobs'],campaign_id=extra['run_id'])
                patch=providers[step['provider']].call(step['reduce'],state=state,config=step.get('config',{}),
                    step=i,campaign=key,outputs=outputs,**extra)
            if not isinstance(patch, dict):
                raise TypeError("Step must return an object")
            con.execute("INSERT INTO evidence VALUES (?,?,?)", (i+1, key, encode({**state, **patch})))
            con.commit()
    finally:
        con.close()
