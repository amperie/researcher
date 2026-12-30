"""Read-only workspace projections. UI identifiers never become arbitrary file paths."""
from datetime import datetime,timezone
from pathlib import Path
from researcher.titles import short_title
from researcher.journal import CampaignJournal
import re
import base64
import binascii
import json
import hashlib
from subprocess import TimeoutExpired
from fastapi import APIRouter,HTTPException
from researcher.execution.queue import QueueReader
from researcher.execution.sdk import home, public
from core.graph.history import safe
from researcher.storage import FileStore, runtime_path
from navigator.archive import identity,label,ROOT,workflow_coverage
from web.history_index import HistoryIndex

router=APIRouter(prefix='/workspace')


def iso(t):
    return datetime.fromtimestamp(t,timezone.utc).isoformat() if t else ''


def read(path):
    return FileStore.load(path)


def row(key,title,profile,status,last,kind,count=1,**kw):
    return dict(id=key,title=title,profile=profile,status=status,last=last,kind=kind,count=count,**kw)


def step(title,stage,status,summary,date='',source='',state=None,groups=None,**kw):
    return dict(title=title,stage=stage,status=status,date=date,source=source,summary=summary,
                state=state or {},groups=groups or {},**kw)


_history_index = HistoryIndex()


def _history_snapshot(file, item):
    s = item["state"]
    if (not isinstance(s, dict) or not isinstance(item.get("writes"), list)
            or not all(isinstance(k, str) for k in item["writes"])
            or not isinstance(item.get("stage"), str) or not isinstance(item.get("date"), str)
            or not isinstance(s.get("trial_context") or {}, dict)
            or not isinstance(s.get("pipeline_outcome") or {}, dict)):
        return None
    # These optional identity fields are used as set/dictionary keys or
    # sorted labels by the existing projection. Skip malformed structured
    # IDs rather than let one snapshot break every workspace request.
    for field in ("root_run_family_id", "campaign_id", "checkpoint_run_id"):
        if s.get(field) is not None and not isinstance(s[field], (str, int, float, bool)):
            return None
    trial_id = (s.get("trial_context") or {}).get("id")
    if trial_id is not None and not isinstance(trial_id, (str, int, float, bool)):
        return None
    for field in ("root_research_direction", "research_direction"):
        if s.get(field) and not isinstance(s[field], str):
            return None
    profile = file.parents[1].name
    name = s.get("root_research_direction") or s.get("research_direction") or profile
    key = "history-" + identity(profile, s.get("root_run_family_id") or s.get("campaign_id") or name)
    return key, profile, name, item


def _history_summary(item):
    state = item["state"]
    fields = ("root_run_family_id", "campaign_id", "campaign_title", "research_direction",
              "loop_index", "iteration", "checkpoint_run_id", "pipeline_outcome")
    compact = {k: state[k] for k in fields if k in state}
    trial = state.get("trial_context") or {}
    compact["trial_context"] = dict(id=trial.get("id"), name=trial.get("name"), failure=bool(trial.get("failure")))
    compact["experiment_artifacts"] = bool(state.get("experiment_artifacts"))
    return dict(state=compact, date=item["date"], stage=item["stage"], error=bool(item.get("error")), writes=[])


def history(root, *, summary=False, wanted=None):
    """Detached snapshots for callers; edits cannot poison the cache."""
    return _history_index.groups(runtime_path(root/'dev/state'), read=read, validate=_history_snapshot,
                                 project=_history_summary if summary else None, wanted=wanted)


def stage_outcome(item):
    state,stage=item['state'],item['stage']
    trial=state.get('trial_context') or {}
    failure=trial.get('failure')
    if item.get('error'):
        return 'failed',item['error']
    if failure and stage in ('prepare_experiment','execute_experiment','evaluate','store_results'):
        origin='execute_experiment' if state.get('experiment_artifacts') else 'prepare_experiment'
        if stage==origin:
            return 'failed',failure
        if stage!='prepare_experiment':
            return 'blocked','No verified result. '+label(origin)+' failed.'
    outcome = state.get('pipeline_outcome') or {}
    if outcome.get('last_stage') == stage and outcome.get('status') in ('partial', 'stopped'):
        return ('partial' if outcome['status']=='partial' else 'blocked'), outcome.get('reason') or 'Stage not verified'
    return 'succeeded',', '.join(label(k) for k in item['writes']) or 'State saved'


def timeline(key,items):
    loops=[]
    last=None
    scoped={}
    for file,profile,name,item in items:
        s=item['state']
        loop=s.get('research_direction') or name
        run_id=s.get('checkpoint_run_id')
        token=(loop,s.get('loop_index'),s.get('iteration'),s.get('trial_context',{}).get('id') if isinstance(s.get('trial_context'),dict) else None)
        if run_id:
            if run_id not in scoped:
                scoped[run_id]=dict(title=loop,steps=[])
                loops.append(scoped[run_id])
            group=scoped[run_id]
            last=None
        else:
            if not loops or token!=last:
                loops.append(dict(title=loop,steps=[]))
                last=token
            group=loops[-1]
        written=item['writes']
        outcome={k:s[k] for k in written if k in s}
        status,summary=stage_outcome(item)
        group['steps'].append(step(label(item['stage']),item['stage'],status,
            summary,item['date'],'Stage snapshot',s,output=outcome))
    if not loops:
        raise HTTPException(404, "No saved snapshots")
    return dict(id=key,title=name,profile=profile,loops=loops)


def execution(j,events,*,local=True):
    stages=j['stages']
    steps=[]
    completed=[]
    for index,name in enumerate(stages):
        done=name in j['results']
        current=j['stage']==name and not done
        status='succeeded' if done else j['state'] if current else 'pending'
        if status == 'queued' and j.get('dependency_status') == 'blocked':
            status = 'blocked'
        # A successful transition points at the next stage in older event records.
        logs=[]
        for event in events:
            msg=event['message']
            if (msg.startswith(name+' exit ') or (' exit ' not in msg and event['stage']==name)):
                logs.append(dict(event,at=iso(event['at'])))
        result=j['results'].get(name,{})
        details={'request':j['request'],'stage':name,'status':status,'events':logs,
                 'prior_evidence':list(completed),
                 'finished_stages':[k for k in stages[:index+1] if k in j['results']]}
        if current:details.update({k:j.get(k) for k in ('host','device','worker','attempts','priority')})
        title=label(name.replace('-',' '))
        if name.startswith('collect-'):title='Verify '+name[8:].replace('-',' ')
        summary=logs[-1]['message'] if logs else 'Waiting for an earlier stage'
        if name=='smoke':title='Smoke test'
        if name=='collect-smoke':title='Verify smoke test'
        if name=='publish':title='Publish & review'
        if current and status=='running':
            summary=f"Running on {j['host']}. "+('Testing a small sample before full evaluation.' if name=='smoke' else
                'Collecting saved results.' if name.startswith('collect-') else
                'Publishing results.' if name=='publish' else
                'Waiting for the next worker update.')
        elif current and status=='blocked':summary=j.get('blocked_reason', 'Blocked by prerequisite.')
        elif current and status=='queued':summary='Waiting for an available worker or a prerequisite.'
        elif done:summary='Stage completed. Select the verification step for scored results.' if name!='publish' else 'Results published.'
        if current and not local and j.get("progress_log"):
            result={**result,"progress_log":j["progress_log"]}
        if local and (current or done):
            log_path=home()/j['id']/(name+'.log')
            if re.fullmatch(r'[a-zA-Z0-9_-]+',name) and log_path.is_file():
                lines = FileStore.tail(log_path).splitlines()
                progress=[x[:200] for x in lines if re.match(r'^(?:step [0-9]|observations |training |Loading|[a-zA-Z0-9_.-]+ [0-9]+ / [0-9]+|passed )',x)]
                if progress:result={**result,'progress_log':progress[-30:]}
        steps.append(step(title,name,status,summary,logs[-1]['at'] if logs else '',
            'Execution event log',details,output=result,metrics=result.get("metrics",{}),presentation=result.get("presentation",{}),total=result.get('total'),files=result.get('files',[])))
        if done:completed.append(dict(stage=name,outputs=list(result)))
    return dict(id='job-'+j['id'],title=label(j['request']['task']),profile=j['host'] or 'Automatic',
                job=j,loops=[dict(title=j['request']['request_id'],steps=steps)])


def campaign_trials(key,loops,profile):
    attempts={}
    for l,part in enumerate(loops):
        for i,event in enumerate(part['steps']):
            if event['stage'] not in ('prepare_experiment','execute_experiment'):continue
            trial=event['state'].get('trial_context') or {}
            uid=trial.get('id')
            if not uid or event['status']=='blocked':continue
            number=attempts[uid]['number'] if uid in attempts else len(attempts)+1
            title=trial.get('name') or 'Trial '+str(number)
            status=event['status']
            if event['stage']=='prepare_experiment' and status=='succeeded':status='prepared'
            attempts[uid]=row(key+'-trial-'+identity(uid),title,profile,status,event['date'],'Trial',
                              parent=key,loop=l,step=i,subtitle=str(uid),number=number)
    return list(attempts.values())


def execution_queue():
    path = home() / "queue.db"
    if path.is_file() and (home() / "config.json").is_file():
        return QueueReader(path)


@router.get('/devices')
def devices():
    client=execution_queue()
    items=client.workers() if client else []
    for _, plugin in extensions():
        if plugin and "explorer.devices" in plugin.methods:
            try:
                items.extend(safe(plugin.call("explorer.devices")))
            except (RuntimeError, ValueError, OSError, TimeoutExpired):
                continue
    return items


def history_row(key,title,profile,status,last,items):
    ids={e['state'].get(k) for *_,e in items for k in ('root_run_family_id','campaign_id')}
    ids -= {None,''}
    try:
        campaign_ids = sorted(ids)
    except TypeError:
        campaign_ids = sorted(ids, key=str)  # Historical scalar IDs can mix types.
    loops=timeline(key,items)['loops']
    coverage=workflow_coverage(s for part in loops for s in part['steps'])
    title = next((e['state']['campaign_title'] for *_, e in items if e['state'].get('campaign_title')), title)
    return row(key,short_title(title, profile),profile,status,last,'Campaign' if coverage=='full' else 'Research',
               coverage=coverage,campaign_ids=campaign_ids,count=len(loops),
               trials=campaign_trials(key,loops,profile))


def provider_row(source,item):
    """Resolve links in the provider's own namespace, including trial deep links."""
    prefix=source+"~" if source else ""
    key=prefix+item["id"]
    if item.get("events"):
        items=[(None,item["profile"],item["title"],e) for e in item["events"]]
        item={**history_row(key,item["title"],item["profile"],item["status"],item["last"],items),
              "campaign_ids":item.get("campaign_ids",[])}
    else:
        item={**item,"id":key}
        if item.get("parent"):item["parent"]=prefix+item["parent"]
        for trial in item.get("trials",[]):
            trial.update(id=prefix+trial["id"],parent=key)
    for link in item.get("links",[]):link["id"]=prefix+link["id"]
    item["namespace"]=prefix
    return safe(item)


@router.get('/runs')
def runs(live:bool=False, limit:int|None=None, cursor:str|None=None):
    if limit is not None or cursor is not None:
        if type(limit) is not int or not 1 <= limit <= 500:
            raise HTTPException(422, "Workspace limit must be between 1 and 500")
        if cursor is not None:
            _decode_cursor(cursor, live)
    rows=[];alerts=[]
    try:
        client=execution_queue()
        for j in client.listing(500) if client else []:
            rows.append(row('job-'+j['id'],label(j['request']['task']),j['host'] or 'Auto','blocked' if j.get('dependency_status') == 'blocked' else j['state'],
                iso(j['updated']),'Execution',subtitle=j['request']['request_id'],campaign_id=j['request'].get('campaign_id'),requestMode=j['request'].get('mode')))
    except Exception:alerts.append('Execution queue unavailable')
    if not live:
        for key,items in history(ROOT, summary=True).items():
            _,profile,title,item=items[-1]
            failed=item.get('error') or (item['state'].get('trial_context') or {}).get('failure')
            outcome = item['state'].get('pipeline_outcome') or {}
            status = 'failed' if failed else 'partial' if outcome.get('status') == 'partial' else 'blocked' if outcome.get('status') == 'stopped' else 'recorded'
            rows.append(history_row(key,title,profile,status,item['date'],items))
    for source, plugin in extensions():
        try:
            data = plugin.call("explorer.runs", live=live)
            for item in data["runs"]:
                if re.fullmatch(r"[\w.-]+",item["id"]):
                    rows.append(provider_row(source,item))
            alerts.extend(safe(data.get("alerts", [])))
        except Exception:
            alerts.append((source or "Primary provider")+" unavailable")
    if not live:
        for name, path in journals().items():
            try:
                rows.append(journal_row(name,path))
            except Exception:
                # A concurrently removed, truncated or incompatible journal is
                # one unavailable source, not a failed entire workspace.
                alerts.append("Journal " + name + " unavailable")
    if limit is None and cursor is None:
        # Legacy response including insertion order remains byte-shape compatible.
        return dict(runs=rows,alerts=alerts)
    return _paginate_runs(rows, alerts, live=live, limit=limit, cursor=cursor)


def _encode_cursor(live, key):
    return base64.urlsafe_b64encode(json.dumps([1, live, *key], separators=(",", ":")).encode()).decode().rstrip("=")


def _decode_cursor(cursor, live):
    try:
        if len(cursor) > 4096:
            raise ValueError
        payload = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
        version, cursor_live, last, key, digest, ordinal = json.loads(payload)
        if (type(version) is not int or version != 1 or type(cursor_live) is not bool
                or cursor_live != live or not isinstance(last, str) or not isinstance(key, str)
                or not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None
                or type(ordinal) is not int or ordinal < 0):
            raise ValueError
        return last, key, digest, -ordinal
    except (ValueError, TypeError, UnicodeError, binascii.Error, RecursionError):
        raise HTTPException(422, "Invalid workspace cursor") from None


def _paginate_runs(rows, alerts, *, live, limit, cursor):
    if type(limit) is not int or not 1 <= limit <= 500:
        raise HTTPException(422, "Workspace limit must be between 1 and 500")
    # Stable keyset order for optional pages. Use row content as a tie
    # breaker independent of provider ordering; the ordinal preserves even
    # identical duplicate rows. "Last" values retain their legacy strings.
    def rank(row):
        digest = hashlib.sha256(json.dumps(row, sort_keys=True, default=str).encode()).hexdigest()
        return str(row.get("last", "")), str(row["id"]), digest
    ordered = sorted(((rank(row), row) for row in rows), key=lambda pair: pair[0], reverse=True)
    after = _decode_cursor(cursor, live) if cursor is not None else None
    page = []
    previous = None
    ordinal = 0
    for prefix, item in ordered:
        ordinal = ordinal + 1 if prefix == previous else 0
        previous = prefix
        key = (*prefix, -ordinal)
        # Descending keys, including reverse ordinal for duplicates.
        if after is not None and key >= after:
            continue
        page.append((key, item))
        if len(page) > limit:
            break
    next_cursor = None
    if len(page) > limit:
        last, key, digest, ordinal = page[limit - 1][0]
        next_cursor = _encode_cursor(live, (last, key, digest, -ordinal))
    return dict(runs=[item for _, item in page[:limit]], alerts=alerts, next_cursor=next_cursor)


def execution_detail(key):
    if key.startswith("job-") and (queue := execution_queue()):
        try:
            return safe(execution(public(queue.get(key[4:])), queue.events(key[4:])))
        except KeyError:
            pass  # Provider-backed execution IDs share this prefix.


def history_detail(key):
    if key.startswith('history-'):
        items=history(ROOT, wanted=key).get(key)
        if items:return safe(timeline(key,items))


def journal_detail(key, compact=False):
    if key.startswith("journal-") and (path := journals().get(key[8:])) is not None:
        steps = []
        try:
            from researcher.presentation import legacy_view
            for i, state in CampaignJournal(path).steps():
                view=legacy_view(state.pop("_view",{}))
                steps.append(step(view.get("title",f"Step {i}"),str(i),"recorded",view.get("summary",""),
                    state=state,**({} if compact else {"output":state}),metrics=view.get("metrics",{}),presentation=view.get("presentation",{}),
                    total=view.get("total"),files=view.get("files",[])))
            return safe(dict(id=key,title=key[8:],profile=journal_profile(path),loops=[dict(title=key[8:],steps=steps)]))
        except Exception as exc:
            raise HTTPException(404, "Unavailable journal evidence") from exc


@router.get('/runs/{key}')
def detail(key:str, compact:bool=False):
    # Keep the v1 route's precedence; scoped UI routes select a specific reader.
    for reader in (execution_detail, history_detail):
        if (data := reader(key)) is not None:
            return data
    if (data := journal_detail(key, compact=compact)) is not None:
        return data
    return extension(key,"explorer.detail")



def extensions():
    import os
    from researcher import Plugin
    if manifest:=os.getenv("RESEARCHER_PRIMARY_EXPLORER"):
        try:
            primary = Plugin(manifest)
        except (ValueError, OSError):
            primary = None
        yield "", primary
    for i, path in enumerate(filter(None,os.getenv("RESEARCHER_EXPLORERS","").split(os.pathsep))):
        try:
            plugin=Plugin(path)
        except (ValueError,OSError):
            plugin=None
        yield f"provider{i}", plugin


def journal_row(name,path):
    key="journal-"+name
    profile=journal_profile(path)
    last=iso(path.stat().st_mtime)
    trials=[]
    for index, step_id, title in CampaignJournal(path).trials(strict=True):
        trials.append(row(f"{key}-trial-{step_id}",title or f"Step {step_id}",profile,
            "recorded",last,"Trial",parent=key,loop=0,step=index,number=len(trials)+1))
    return row(key,name,profile,"recorded",last,"Campaign",coverage="journal",trials=trials)


def journal_profile(path):
    return CampaignJournal(path).profile()


def journals():
    import os
    if os.getenv("RESEARCHER_JOURNALS")=="":return {}
    root = runtime_path(os.environ.get("RESEARCHER_JOURNALS","dev/journals")).resolve()
    return {p.stem:p for p in FileStore.match(root, "*.db") if p.is_file() and not p.is_symlink() and p.resolve().parent == root}


def extension_call(plugin, key, name, method, **params):
    """Call a selected provider without interpreting a key as a built-in run."""
    try:
        data=safe(plugin.call(method,key=name,**params))
        if method=="explorer.detail":
            if not isinstance(data, dict):
                raise ValueError("Invalid evidence detail")
            if data.get("projection")=="history":
                return timeline(key,[(None,data["profile"],data["title"],item) for item in data["snapshots"]])
            if data.get("projection")=="execution":
                view=execution(data["job"],data["events"],local=False)
                data={**view,"title":data["title"],"profile":data["profile"]}
            data["id"]=key
        return data
    except TimeoutExpired as exc:
        raise HTTPException(504, "Evidence provider timed out") from exc
    except (ValueError,RuntimeError,OSError,TypeError,KeyError,AttributeError,OverflowError):
        raise HTTPException(404,"Unavailable evidence") from None


def extension(key, method, **params):
    source, _, name = key.rpartition("~")
    for prefix, plugin in extensions():
        if plugin and prefix == source and re.fullmatch(r"[\w.-]+",name):
            return extension_call(plugin, key, name, method, **params)
    raise HTTPException(404,"Unavailable evidence")


@router.get("/runs/{key}/artifacts/{handle}")
def artifact(key:str, handle:str):
    return extension(key,"explorer.artifact",handle=handle)
