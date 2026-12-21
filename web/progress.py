"""Read-only workspace projections. UI identifiers never become arbitrary file paths."""
from datetime import datetime,timezone
from pathlib import Path
import json
import re
from fastapi import APIRouter,HTTPException
try:
    from core.execution import Researcher
    from core.execution.sdk import home
except ModuleNotFoundError as exc:
    if exc.name!='core.execution':raise
    Researcher=None
    def home():return Path.home()/'.researcher-execution'
from core.graph.history import safe
from researcher.storage import runtime_path
from navigator.archive import identity,label,ROOT,workflow_coverage

router=APIRouter(prefix='/workspace')


def iso(t):
    return datetime.fromtimestamp(t,timezone.utc).isoformat() if t else ''


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def row(key,title,profile,status,last,kind,count=1,**kw):
    return dict(id=key,title=title,profile=profile,status=status,last=last,kind=kind,count=count,**kw)


def step(title,stage,status,summary,date='',source='',state=None,groups=None,**kw):
    return dict(title=title,stage=stage,status=status,date=date,source=source,summary=summary,
                state=state or {},groups=groups or {},**kw)


def history(root):
    families={}
    for file in sorted(runtime_path(root/'dev/state').glob('*/history/*.json')):
        try:
            item=read(file)
            s=item['state']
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
    return 'succeeded',', '.join(label(k) for k in item['writes']) or 'State saved'


def timeline(key,items):
    loops=[]
    for file,profile,name,item in items:
        s=item['state']
        loop=s.get('research_direction') or name
        token=(loop,s.get('loop_index'),s.get('iteration'),s.get('trial_context',{}).get('id') if isinstance(s.get('trial_context'),dict) else None)
        if not loops or token!=last:
            loops.append(dict(title=loop,steps=[]))
            last=token
        written=item['writes']
        outcome={k:s[k] for k in written if k in s}
        status,summary=stage_outcome(item)
        loops[-1]['steps'].append(step(label(item['stage']),item['stage'],status,
            summary,item['date'],'Stage snapshot',s,output=outcome))
    return dict(id=key,title=name,profile=profile,loops=loops)


def execution(j,events,*,local=True):
    stages=j['stages']
    steps=[]
    completed=[]
    for index,name in enumerate(stages):
        done=name in j['results']
        current=j['stage']==name and not done
        status='succeeded' if done else j['state'] if current else 'pending'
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
        elif current and status=='queued':summary='Waiting for an available worker or a prerequisite.'
        elif done:summary='Stage completed. Select the verification step for scored results.' if name!='publish' else 'Results published.'
        if current and not local and j.get("progress_log"):
            result={**result,"progress_log":j["progress_log"]}
        if local and (current or done):
            log_path=home()/j['id']/(name+'.log')
            if re.fullmatch(r'[a-zA-Z0-9_-]+',name) and log_path.is_file():
                with log_path.open('rb') as f:
                    f.seek(max(0,log_path.stat().st_size-8192))
                    lines=f.read().decode('utf8','replace').splitlines()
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


def sdk():
    if Researcher and (home()/'queue.db').exists() and (home()/'config.json').exists():return Researcher()


@router.get('/devices')
def devices():
    client=sdk()
    items=client.workers() if client else []
    for _, plugin in extensions():
        if plugin and "explorer.devices" in plugin.methods:
            try:
                items.extend(safe(plugin.call("explorer.devices")))
            except (RuntimeError, ValueError, OSError):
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
        client=sdk()
        for j in client.jobs(500) if client else []:
            rows.append(row('job-'+j['id'],label(j['request']['task']),j['host'] or 'Auto',j['state'],
                iso(j['updated']),'Execution',subtitle=j['request']['request_id'],campaign_id=j['request'].get('campaign_id'),requestMode=j['request'].get('mode')))
    except Exception:alerts.append('Execution queue unavailable')
    if not live:
        for key,items in history(ROOT).items():
            _,profile,title,item=items[-1]
            failed=item.get('error') or (item['state'].get('trial_context') or {}).get('failure')
            rows.append(history_row(key,title,profile,'failed' if failed else 'recorded',item['date'],items))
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


def get_job(key):
    try:
        client=sdk()
        if client:return client.job(key[4:])
    except KeyError:pass
    raise HTTPException(404,'Unknown execution')


@router.get('/runs/{key}')
def detail(key:str):
    if key.startswith('job-') and sdk() is not None:
        job=get_job(key)
        result=execution(job.status(),job.events())
        return safe(result)
    if key.startswith('history-'):
        items=history(ROOT).get(key)
        if items:return safe(timeline(key,items))
    if key.startswith("journal-") and key[8:] in journals():
        import sqlite3
        from contextlib import closing
        path = journals()[key[8:]]
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
            steps=[]
            for i, raw in db.execute("select step,state from evidence order by step"):
                state=json.loads(raw)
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
    import sqlite3
    from contextlib import closing
    key="journal-"+name
    profile=journal_profile(path)
    last=iso(path.stat().st_mtime)
    trials=[]
    try:
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
            results=db.execute("""select step,json_extract(state,'$._view.title'),
                json_type(state,'$._view.metrics') from evidence order by step""")
            for index,(step_id,title,metrics) in enumerate(results):
                if metrics=='object':
                    trials.append(row(f"{key}-trial-{step_id}",title or f"Step {step_id}",profile,
                        "recorded",last,"Trial",parent=key,loop=0,step=index,number=len(trials)+1))
    except sqlite3.Error:
        pass
    return row(key,name,profile,"recorded",last,"Campaign",coverage="journal",trials=trials)


def journal_profile(path):
    import sqlite3
    from contextlib import closing
    try:
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
            row=db.execute("""select json_extract(state,'$._view.profile') from evidence
                where json_type(state,'$._view.profile')='text' order by step limit 1""").fetchone()
            return row[0] if row and row[0] else "Campaign"
    except sqlite3.Error:
        return "Campaign"


def journals():
    import os
    if os.getenv("RESEARCHER_JOURNALS")=="":return {}
    root = runtime_path(os.environ.get("RESEARCHER_JOURNALS","dev/journals")).resolve()
    return {p.stem:p for p in root.glob("*.db") if p.is_file() and not p.is_symlink() and p.resolve().parent == root}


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
            except (ValueError,RuntimeError):
                break
    raise HTTPException(404,"Unavailable evidence")


@router.get("/runs/{key}/artifacts/{handle}")
def artifact(key:str, handle:str):
    return extension(key,"explorer.artifact",handle=handle)
