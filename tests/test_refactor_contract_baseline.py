"""Version-1 compatibility characterizations; no external infrastructure."""
import json
import inspect
import pytest

from researcher import Plugin, run
from researcher.bridge import Remote


def test_wire_and_shallow_patch_compatibility(tmp_path):
    (tmp_path / "worker.py").write_text("""
import json, sys
from pathlib import Path
request = json.load(sys.stdin)
Path('requests.jsonl').open('a').write(json.dumps(request) + '\\n')
if request['method'] == 'first':
    result = {'nested': {'new': True}, 'unchanged': 1, '_view': {'title': 'First'}}
elif request['method'] == 'second':
    assert '_view' not in request['params']['state']
    result = {'done': True, '_view': {'title': 'Second'}}
else:
    result = request['params']
print(json.dumps({'api': 'researcher/1', 'result': result, 'optional_future_metadata': 'ignored'}))
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"api": "researcher/1", "command": ["{python}", "worker.py"],
                                    "methods": ["first", "second", "echo"], "future_field": True}))
    campaign = tmp_path / "campaign.json"
    campaign.write_text(json.dumps({"api": "researcher/1", "providers": {"x": "manifest.json"},
                                    "initial": {"nested": {"old": True}, "preserved": 5},
                                    "steps": [{"provider": "x", "method": "first", "config": {"seed": 1}},
                                              {"provider": "x", "method": "second"}]}))
    db = tmp_path / "journal.db"
    first = run(campaign, db, limit=1)
    assert first == {"nested": {"new": True}, "preserved": 5, "unchanged": 1, "_view": {"title": "First"}}
    assert run(campaign, db)["done"] is True
    assert Plugin(manifest).call("echo", value=7) == {"value": 7}
    requests = [json.loads(line) for line in (tmp_path / "requests.jsonl").read_text().splitlines()]
    assert requests[0]["api"] == "researcher/1"
    assert requests[0]["params"]["config"] == {"seed": 1}
    assert requests[0]["params"]["step"] == 0
    assert requests[0]["params"]["campaign"] == requests[1]["params"]["campaign"]
    assert requests[1]["params"]["state"]["nested"] == {"new": True}
    assert set(requests[0]["params"]) == {"state", "config", "step", "campaign"}
    remote = Remote(manifest, config={"host": "local"}, context=lambda: {"totalTokens": 7})
    assert remote.echo(42, mode="test") == {"args": [42], "kwargs": {"mode": "test"},
                                             "config": {"host": "local"}, "context": {"totalTokens": 7}}
    with pytest.raises(AttributeError):
        remote.unknown


def test_public_sdk_signatures():
    assert list(inspect.signature(run).parameters) == ["campaign", "db", "limit"]
    assert list(inspect.signature(Plugin.call).parameters) == ["self", "method", "params"]


def test_existing_explorer_routes():
    from web.app import app
    routes = {(method.upper(), path) for path, operations in app.openapi()["paths"].items()
              for method in operations}
    assert {
        ("GET", "/"), ("GET", "/api/runs"), ("GET", "/api/runs/{profile_name}/{record_id}"),
        ("GET", "/runs"), ("GET", "/runs/{key}"), ("POST", "/runs/{key}/ask"),
        ("GET", "/workspace/runs"), ("GET", "/workspace/runs/{key}"),
        ("GET", "/workspace/runs/{key}/artifacts/{handle}"), ("GET", "/workspace/devices"),
        ("POST", "/api/admin/orphans/scan"), ("POST", "/api/admin/orphans/delete"),
    } <= routes
