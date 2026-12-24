"""Correlation without changes to provider JSON, result shapes or log payloads."""
import json
import logging
import os
import sys
from subprocess import run

import pytest

from researcher import Plugin
from researcher.events import context, emit, environment, scope, span


def fixture(tmp_path):
    manifest = tmp_path / "provider.json"
    manifest.write_text(json.dumps({"api":"researcher/1","command":["{python}","worker.py"],"methods":["measure","bad"]}))
    (tmp_path / "worker.py").write_text("""
import json,sys,os
request=json.load(sys.stdin)
if request['method']=='bad':
    sys.exit(7)
print(json.dumps(dict(api=request['api'],result={
    'original':request, 'correlation':{k:v for k,v in os.environ.items() if k.startswith('RESEARCHER_')},
    'usage':{'input_tokens':3,'total_tokens':5}
})))
""")
    return manifest


def events(caplog):
    return [row.researcher_event for row in caplog.records if hasattr(row, "researcher_event")]


def test_span_provider_env_scope_and_wire(tmp_path, caplog):
    caplog.set_level(logging.INFO, logger="researcher.events")
    plugin = Plugin(fixture(tmp_path))
    with scope(campaign_id="campaign", run_id="run", stage="sample-stage", trial_id="trial", attempt_id="attempt"):
        result = plugin.call("measure", config={"token":"private-example"}, state={"data":9})
        assert context()["run_id"] == "run"
        assert result["original"] == {
            "api":"researcher/1", "method":"measure",
            "params":{"config":{"token":"private-example"},"state":{"data":9}}}
        actual = result["correlation"]
        assert actual["RESEARCHER_RUN_ID"] == "run"
        assert actual["RESEARCHER_TRIAL_ID"] == "trial"
        assert actual["RESEARCHER_ATTEMPT_ID"] == "attempt"
        assert actual["RESEARCHER_CAMPAIGN_ID"] == "campaign"
        assert actual["RESEARCHER_STAGE"] == "sample-stage"
        assert "RESEARCHER_CALL_ID" in actual
    start, end = events(caplog)
    assert start["status"] == "started"
    assert end["status"] == "completed"
    assert end["call_id"] == start["call_id"] == actual["RESEARCHER_CALL_ID"]
    assert end["duration_ms"] > 0
    assert end["measurements"] == {"input_tokens":3,"total_tokens":5}
    assert "private-example" not in caplog.text
    assert context().get("run_id") != "run"


def test_error_trace_no_payload_and_nested_scope(tmp_path,caplog):
    caplog.set_level(logging.INFO,logger="researcher.events")
    plugin=Plugin(fixture(tmp_path))
    with span("outer", run_id="one"):
        with pytest.raises(RuntimeError):
            with scope(stage="work"):
                plugin.call("bad", raw="do-not-log")
        assert environment()["RESEARCHER_RUN_ID"] == "one"
        emit("projection", "failed", counts={"failed_projections":1,"secret":99,"total_tokens":10**100})
    rows=events(caplog)
    assert [r["status"] for r in rows]==["started","started","error","failed","completed"]
    assert rows[2]["error_type"] == "ProviderError"
    assert rows[3]["measurements"] == {"failed_projections":1}
    assert "do-not-log" not in caplog.text


def test_cli_events_stderr_only(tmp_path):
    m=fixture(tmp_path)
    campaign=tmp_path/"campaign.json"
    campaign.write_text(json.dumps({"api":"researcher/1","providers":{"p":m.name},
                                   "initial":{},"steps":[{"provider":"p","method":"measure"}]}))
    result=run([sys.executable,"-m","researcher",str(campaign),"--db",str(tmp_path/"run.db")],
               env={**os.environ,"RESEARCHER_EVENTS":"1"},capture_output=True,text=True,check=True)
    assert isinstance(json.loads(result.stdout),dict)
    lines=[json.loads(line) for line in result.stderr.splitlines() if line.startswith("{")]
    assert len(lines)>=2 and any(r["operation"]=="provider.measure" for r in lines)


def test_broken_event_sink_cannot_change_provider_outcome(tmp_path):
    class Broken(logging.Handler):
        def emit(self, record):
            raise OSError("sink offline")
    logger = logging.getLogger("researcher.events")
    original_level = logger.level
    sink = Broken()
    logger.setLevel(logging.INFO)
    logger.addHandler(sink)
    try:
        result = Plugin(fixture(tmp_path)).call("measure", state={})
        assert result["original"]["method"] == "measure"
        with pytest.raises(RuntimeError, match="exited with 7"):
            Plugin(tmp_path/"provider.json").call("bad")
    finally:
        logger.removeHandler(sink)
        logger.setLevel(original_level)
