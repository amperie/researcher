"""Read-only workspace projections. UI identifiers never become arbitrary file paths."""
from datetime import datetime,timezone
from pathlib import Path
from researcher.journal import CampaignJournal
import re
from subprocess import TimeoutExpired
from fastapi import APIRouter,HTTPException
from researcher.execution.queue import QueueReader
from researcher.execution.sdk import home, public
from core.graph.history import safe
from researcher.storage import FileStore, runtime_path
from navigator.archive import identity,label,ROOT,workflow_coverage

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


def history(root):
    families={}
    for file in sorted(FileStore.match(runtime_path(root/'dev/state'), '*/history/*.json')):
        try:
            item=read(file)
            s=item['state']
            if (not isinstance(s, dict) or not isinstance(item.get("writes"), list)
                    or not all(isinstance(k, str) for k in item["writes"])
                    or not isinstance(item.get("stage"), str) or not isinstance(item.get("date"), str)
                    or not isinstance(s.get("trial_context") or {}, dict)):
                continue
            profile=file.parents[1].name
            name=s.get('root_research_direction') or s.get('research_direction') or profile
            key='history-'+identity(profile,s.get('root_run_family_id') or s.get('campaign_id') or name)
            families.setdefault(key,[]).append((file,profile,name,item))
        except (OSError,ValueError,KeyError,TypeError):continue
    return families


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
    loops=timeline(key,items)['loops']
    coverage=workflow_coverage(s for part in loops for s in part['steps'])
    return row(key,title,profile,status,last,'Campaign' if coverage=='full' else 'Research',
               coverage=coverage,campaign_ids=sorted(ids-{None,''}),count=len(loops),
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
def runs(live:bool=False):
    rows=[];alerts=[]
    try:
        client=execution_queue()
        for j in client.listing(500) if client else []:
            rows.append(row('job-'+j['id'],label(j['request']['task']),j['host'] or 'Auto','blocked' if j.get('dependency_status') == 'blocked' else j['state'],
                iso(j['updated']),'Execution',subtitle=j['request']['request_id'],campaign_id=j['request'].get('campaign_id'),requestMode=j['request'].get('mode')))
    except Exception:alerts.append('Execution queue unavailable')
    if not live:
        for key,items in history(ROOT).items():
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
            alerts.append(source+" unavailable")
    if not live:
        for name, path in journals().items():
            rows.append(journal_row(name,path))
    return dict(runs=rows,alerts=alerts)


@router.get('/runs/{key}')
def detail(key:str):
    if key.startswith("job-") and (queue := execution_queue()):
        try:
            return safe(execution(public(queue.get(key[4:])), queue.events(key[4:])))
        except KeyError:
            pass  # Provider-backed execution IDs share this prefix.
    if key.startswith('history-'):
        items=history(ROOT).get(key)
        if items:return safe(timeline(key,items))
    if key.startswith("journal-") and key[8:] in journals():
        path = journals()[key[8:]]
        steps = []
        for i, state in CampaignJournal(path).steps():
            view=state.pop("_view",{})
            steps.append(step(view.get("title",f"Step {i}"),str(i),"recorded",view.get("summary",""),
                state=state,output=state,metrics=view.get("metrics",{}),presentation=view.get("presentation",{}),
                total=view.get("total"),files=view.get("files",[])))
        return safe(dict(id=key,title=key[8:],profile=journal_profile(path),loops=[dict(title=key[8:],steps=steps)]))
    return extension(key,"explorer.detail")



def extensions():
    import os
    from researcher import Plugin
    if manifest:=os.getenv("RESEARCHER_PRIMARY_EXPLORER"):
        yield "", Plugin(manifest)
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
    for index, step_id, title in CampaignJournal(path).trials():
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


def extension(key, method, **params):
    source, _, name = key.rpartition("~")
    for prefix, plugin in extensions():
        if plugin and prefix == source and re.fullmatch(r"[\w.-]+",name):
            try:
                data=safe(plugin.call(method,key=name,**params))
                if method=="explorer.detail":
                    if data.get("projection")=="history":
                        return timeline(key,[(None,data["profile"],data["title"],item) for item in data["snapshots"]])
                    if data.get("projection")=="execution":
                        view=execution(data["job"],data["events"],local=False)
                        data={**view,"title":data["title"],"profile":data["profile"]}
                    data["id"]=key
                return data
            except TimeoutExpired as exc:
                raise HTTPException(504, "Evidence provider timed out") from exc
            except (ValueError,RuntimeError,OSError):
                break
    raise HTTPException(404,"Unavailable evidence")


@router.get("/runs/{key}/artifacts/{handle}")
def artifact(key:str, handle:str):
    return extension(key,"explorer.artifact",handle=handle)
