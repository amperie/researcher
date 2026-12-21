import json
import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock

import mongomock
import pytest
from web import progress,service


def test_shared_store(monkeypatch):
    client=mongomock.MongoClient()
    monkeypatch.setattr('core.results.pymongo.MongoClient', lambda *a, **kw: client)
    for name,value in [('beta',9),('alpha',0)]:
        client.db.results.insert_one(dict(profile=name,experiment_id='same',root_run_family_id='shared',
            proposal_name='same',metrics={'distance':value},proposal={'item':name}))
    profile=dict(name='alpha',storage=dict(mongodb_results_db='db',mongodb_results_collection='results'),evaluation={'primary_metric':'distance'},explorer={'fields':{'item':'Sample'}})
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
    monkeypatch.setattr('core.artifacts.store.MongoArtifactMetadataStore',lambda **kw:store)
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


def test_provider_campaign_links_and_trials():
    from web.progress import provider_row
    stages=['research','ideate','implement','prepare_experiment','execute_experiment','evaluate','director']
    events=[dict(stage=s,date='2026',writes=[],state={'trial_context':{'id':'t1'}}) for s in stages]
    def campaign(source):
        return provider_row(source,dict(id='history-1',title='Study',kind='Research',status='recorded',
            last='2026',profile='alpha',campaign_ids=['shared'],events=events))
    first,second=campaign('one'),campaign('two')
    assert first['coverage']=='full' and first['campaign_ids']==['shared']
    trial,=first['trials']
    assert trial['parent']==first['id'] and trial['step']==4
    assert second['trials'][0]['id']!=trial['id']
    linked=provider_row('one',dict(id='result',links=[dict(id='history-1')]))
    assert linked['links'][0]['id']==first['id']
