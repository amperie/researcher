import json
import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock

import mongomock
import pytest
from web import progress,service


def test_shared_store(monkeypatch):
    client=mongomock.MongoClient()
    monkeypatch.setattr(service,'_results_store',lambda _: (client,'db','results'))
    for name,value in [('beta',9),('alpha',0)]:
        client.db.results.insert_one(dict(profile=name,experiment_id='same',root_run_family_id='shared',
            proposal_name='same',metrics={'distance':value},proposal={'item':name}))
    profile=dict(name='alpha',evaluation={'primary_metric':'distance'},explorer={'fields':{'item':'Sample'}})
    rows=service._raw_result_summaries(profile,limit=1,seen_ids=set())
    assert len(rows)==1 and rows[0]['primary_metric_value']==0
    assert rows[0]['display_fields']=={'Sample':'alpha'}
    assert service._raw_result_record(profile,'same')['metadata']['profile']=='alpha'
    assert [x['metadata']['profile'] for x in service._raw_family_records(profile,'shared')]==['alpha']


def test_foreign_records(monkeypatch):
    memory=Mock()
    foreign=dict(record_id='other',domain='beta',object_type='experiment_result',metadata={'proposal_name':'same'})
    memory.document_store.get.return_value=foreign
    memory.find_records.return_value=[foreign]
    ctx=SimpleNamespace(name='alpha',profile={'name':'alpha'},memory_service=memory)
    monkeypatch.setattr(service,'_load_context',lambda _:ctx)
    monkeypatch.setattr(service,'_raw_result_record',lambda *_:None)
    with pytest.raises(KeyError):service.get_run_bundle('alpha','other')
    assert not service._related_records(ctx,{'metadata':{'proposal_name':'same'}})
    store=Mock()
    store.find.return_value=[dict(artifact_id='other',profile_name='beta')]
    store.get.return_value=dict(artifact_id='foreign',profile_name='beta')
    monkeypatch.setattr(service,'MongoArtifactMetadataStore',lambda **kw:store)
    monkeypatch.setattr(service,'get_config',lambda:SimpleNamespace(mongo_url=''))
    assert not service._artifact_records(ctx.profile,{'blob_refs':[{'artifact_id':'foreign'}]},foreign['metadata'])


def test_journal_profile(tmp_path,monkeypatch):
    monkeypatch.setenv('RESEARCHER_JOURNALS',str(tmp_path))
    for name in ('alpha','beta'):
        with sqlite3.connect(tmp_path/(name+'.db')) as con:
            con.execute('create table evidence(step int,state text)')
            con.execute('insert into evidence values(1,?)',(json.dumps({'_view':{'profile':name}}),))
            con.execute("insert into evidence values(2,'{}')")
        assert progress.detail('journal-'+name)['profile']==name
        assert progress.journal_profile(tmp_path/(name+'.db'))==name


def test_provider_detail(monkeypatch):
    class Example:
        def call(self,method,key):
            if key=='run':
                job=dict(id='r',stage='verify',host='local',stages=['verify'],state='succeeded',
                         request=dict(task='trial',request_id='r'),
                         results={'verify':dict(metrics={'a':0},files=[dict(name='a')])})
                return dict(projection='execution',title='Experiment',profile='alpha',job=job,events=[])
            return dict(projection='history',title='Review',profile='beta',
                        snapshots=[dict(stage='research',date='2026',state={'value':12},writes=['value'])])
    monkeypatch.setattr(progress,'extensions',lambda:[('example',Example())])
    a=progress.detail('example~run')
    b=progress.detail('example~history')
    assert (a['profile'],a['id'])==('alpha','example~run')
    assert a['loops'][0]['steps'][0]['files'][0]['name']=='a'
    assert (b['profile'],b['id'])==('beta','example~history')
    assert b['loops'][0]['steps'][0]['output']=={'value':12}
