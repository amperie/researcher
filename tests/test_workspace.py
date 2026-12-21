"""Read-only test coverage for the unified explorer."""
import json
from pathlib import Path

from fastapi.testclient import TestClient
from core.graph.history import record
from web import progress
from web.app import app
from navigator.app import app as old_entrypoint


def test_same_workspace():
    assert app is old_entrypoint
    with TestClient(app) as c:
        assert 'Experiment explorer' in c.get('/').text
        for name in ('workspace.css','workspace.js','records.css','records.js'):
            assert c.get('/static/'+name).status_code==200


def test_history_keeps_repeated_stages_and_redacts(tmp_path):
    folder=tmp_path/'dev/state/example'
    for i in range(2):
        state=dict(root_run_family_id='a',research_direction='Test',ideas=[i],scientific_state={
            'accepted':False,'api_key':'sensitive','nested':{'type':'thinking','text':'sensitive'}})
        record(folder,'ideate',state,{'ideas':state['ideas']})
    record(folder,'evaluate',state,error='RuntimeError')
    groups=progress.history(tmp_path)
    assert len(groups)==1
    key=next(iter(groups))
    timeline=progress.timeline(key,groups[key])
    steps=timeline['loops'][0]['steps']
    assert [s['output'] for s in steps]==[{'ideas':[0]},{'ideas':[1]},{}]
    assert steps[-1]['status']=='failed'
    assert 'sensitive' not in json.dumps(timeline)
    assert steps[0]['state']['scientific_state']['accepted'] is False


def test_execution_history_includes_queued_and_pending():
    j=dict(id='a',request={'task':'ordinary','request_id':'test'},stage='seed-42',
           stages=['smoke','seed-42','publish'],results={'smoke':{}},state='running',host='test')
    events=[dict(at=100,stage='seed-42',message='smoke exit 0',state='queued'),
            dict(at=101,stage='seed-42',message='claimed',state='running')]
    steps=progress.execution(j,events)['loops'][0]['steps']
    assert [s['status'] for s in steps]==['succeeded','running','pending']
    assert [s['state']['events'][0]['message'] for s in steps[:2]]==['smoke exit 0','claimed']
    assert steps[1]['state']['finished_stages']==['smoke']


def test_recorded_failures_and_blocked_stages(tmp_path, monkeypatch):
    monkeypatch.setattr(progress, 'ROOT', tmp_path)
    monkeypatch.setattr(progress, 'execution_queue', lambda: None)
    monkeypatch.setenv('RESEARCHER_JOURNALS',str(tmp_path))
    monkeypatch.delenv('RESEARCHER_EXPLORERS',raising=False)
    folder = tmp_path/'dev/state/test'
    state = dict(trial_context={'id':'a', 'failure':'invalid parameters'})
    for stage in ['prepare_experiment', 'execute_experiment', 'evaluate', 'store_results', 'director']:
        record(folder, stage, state)
    run, = progress.runs()['runs']
    assert run['status'] == 'failed'
    items = progress.history(tmp_path)[run['id']]
    steps = progress.timeline(run['id'], items)['loops'][0]['steps']
    assert [s['status'] for s in steps] == ['failed','blocked','blocked','blocked','succeeded']
    assert steps[0]['summary'] == 'invalid parameters'
    state['experiment_artifacts'] = [{'artifact_id':'a'}]
    assert progress.stage_outcome(dict(stage='execute_experiment', state=state))[0] == 'failed'
