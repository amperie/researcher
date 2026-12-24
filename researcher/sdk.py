from researcher.storage import FileStore
import hashlib
import json
import os
from .journal import CampaignJournal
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
        self.spec = FileStore.load(path)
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
    spec = FileStore.load(path)
    if not isinstance(spec, dict) or not isinstance(spec.get("initial", {}), dict):
        raise ValueError("Invalid campaign state")
    if limit is not None and (type(limit) is not int or limit < 0):
        raise ValueError("Invalid step limit")
    manifests = spec.get("providers")
    if not isinstance(manifests, dict) or not manifests or not all(isinstance(v, str) and v for v in manifests.values()):
        raise ValueError("Invalid providers")
    providers = {k: Plugin(path.parent / v) for k, v in manifests.items()}
    steps = spec.get("steps")
    if spec.get("api") != "researcher/1" or not isinstance(steps, list) or not steps:
        raise ValueError("Invalid campaign")
    hosts=FileStore.load(path.parent/spec['hosts']) if 'hosts' in spec else {}
    for step in steps:
        if (not isinstance(step, dict) or not isinstance(step.get("provider"), str)
                or step["provider"] not in providers or not isinstance(step.get("method"), str)
                or ("reduce" in step and not isinstance(step["reduce"], str))):
            raise ValueError("Invalid campaign step")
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
    with CampaignJournal(db).writer() as journal:
        extra = {"run_id": journal.run_id()} if hosts else {}
        while True:
            stop_after = len(steps) if limit is None else min(limit, len(steps))
            i, state = journal.resume(key, spec.get("initial", {}), limit=stop_after)
            if i == len(steps) or (limit is not None and i >= limit):
                return state
            step = steps[i]
            state = dict(state)
            state.pop("_view", None)
            provider = providers[step["provider"]]
            try:
                patch = provider.call(step["method"], state=state,
                    config=step.get("config", {}), step=i, campaign=key,**extra)
            except subprocess.TimeoutExpired:
                # A lost response can hide an already-completed external effect.
                journal.uncertain = True
                raise
            except Exception:
                # Existing v1 providers may correct reported failures and resume.
                # New providers can require explicit reconciliation on any failure.
                journal.uncertain = provider.spec.get("recovery_policy") == "reconcile"
                raise
            # Any failure after a successful call is an ambiguous commit, not a
            # license to run the provider again.
            journal.uncertain = True
            if 'reduce' in step:
                from .execution.batch import dispatch
                folder=Path(str(db)+'.jobs')/extra['run_id']/str(i)
                outputs=dispatch(folder,hosts,patch['jobs'],campaign_id=extra['run_id'])
                patch=provider.call(step['reduce'],state=state,config=step.get('config',{}),
                    step=i,campaign=key,outputs=outputs,**extra)
            if not isinstance(patch, dict):
                raise TypeError("Step must return an object")
            journal.append(i+1, key, encode({**state, **patch}))
