import json
import sys
import pytest
from researcher import run
from researcher.execution.batch import Batch
from researcher.execution.queue import Queue


def test_busy(tmp_path):
    q=Queue(tmp_path/'q.db')
    uid=q.submit(dict(task='x',priority=0,request_id='r',host='h'),['run'])['id']
    claim=q.claim('w','h',lambda j:True,'gpu')
    q.finish(claim,False,'busy',busy=True)
    job=q.get(uid)
    assert job['attempts']==0 and job['state']=='queued' and 'device' not in job


def test_filter(tmp_path):
    b=Batch(tmp_path,{'h':{'cwd':'.'}},{'x':dict(argv=['a'],host='h')})
    j=dict(host='h',request=dict(task='x'))
    info=dict(device='GPU-1',free=7900,total=8000,utilization=0)
    assert b.accepts(j,'h',info)
    assert not b.accepts(j,'h',dict(info,free=4000))
    assert not b.accepts(j,'h',dict(info,utilization=77))
    assert not b.accepts(j,'other',info)
    for argv in ([], 'shell',[3]):
        with pytest.raises(ValueError):Batch(tmp_path,{'h':{'cwd':'.'}},{'x':dict(argv=argv,host='h')})


def test_batch(tmp_path):
    api='researcher/1'
    def save(name,x):
        p=tmp_path/name
        p.write_text(json.dumps(x))
        return p
    save('hosts.json',dict(local=dict(cpu=True,cwd=str(tmp_path))))
    save('plugin.json',dict(api=api,command=['{python}','p.py'],methods=['plan','reduce']))
    spec=save('run.json',dict(api=api,hosts='hosts.json',providers={'p':'plugin.json'},
        steps=[dict(provider='p',method='plan',reduce='reduce')]))
    (tmp_path/'p.py').write_text("""import json,sys
r=json.load(sys.stdin)
job=dict(host='local',device='cpu',argv=['{python}','worker.py'])
result={'jobs':{'x':job}} if r['method']=='plan' else r['params']['outputs']['x']['output']
print(json.dumps(dict(api=r['api'],result=result)))""")
    worker=tmp_path/'worker.py'
    worker.write_text("""import os,json
assert os.environ['CUDA_VISIBLE_DEVICES']==''
print(json.dumps({'value':42}))""")
    db=tmp_path/'test.db'
    assert run(spec,db)=={'value':42}
    worker.unlink()
    assert run(spec,db)=={'value':42}
    save('hosts.json',{})
    with pytest.raises(ValueError):run(spec,db)


def test_campaign_scope_and_dependency_retry(tmp_path,monkeypatch):
    from researcher.execution.sdk import Researcher
    from researcher.execution.lineage import campaign
    from types import SimpleNamespace
    sdk=Researcher(tmp_path,adapter=SimpleNamespace(catalog={'fit':{}},plan=lambda spec:['run']))
    monkeypatch.delenv('RESEARCHER_CAMPAIGN_ID',raising=False)
    token=campaign.set('alpha')
    try:
        parent=sdk.submit('fit')
    finally:
        campaign.reset(token)
    child=sdk.submit('fit',after=parent,request_id='child')
    assert child.status()['request']['campaign_id']=='alpha'
    assert sdk.submit('fit',after=parent,request_id='child').id==child.id
    assert 'campaign_id' not in sdk.submit('fit').status()['request']
    with pytest.raises(ValueError):sdk.submit('fit',campaign_id='bad/path')
