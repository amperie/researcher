import io
import json
import sys
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from core.plugins import execution, job_runner as jobs, framework_tasks, task_runner
from researcher.execution import api, client


def test_queue_api(tmp_path):
    token = "x" * 40
    adapter = Mock(catalog={"demo": {}})
    adapter.plan.return_value = ["compute"]
    with TestClient(api.create(tmp_path, token, adapter=adapter, run=False)) as http:
        assert http.get("/v1/tasks").status_code == 401
        http.headers["Authorization"] = "Bearer " + token
        assert "demo" in http.get("/v1/tasks").json()
        assert not http.get("/v1/workers").json()
        body = dict(task="demo", request_id="one")
        submit = lambda **kw: http.post("/v1/jobs", json={**body, **kw})
        first = submit().json()
        assert submit().json()["id"] == first["id"]
        assert submit(priority=2).status_code == 409
        assert submit(task="other").status_code == 422
        assert submit(after="a" * 32).status_code == 404
        path = "/v1/jobs/" + first["id"]
        assert len(http.get("/v1/jobs").json()) == 1
        assert "lease" not in http.get(path).json()
        for action, state in [
            ("priority?priority=4", "queued"),
            ("cancel", "cancelled"),
            ("resume", "queued"),
        ]:
            assert http.post(path + "/" + action).json()["state"] == state
        assert len(http.get(path + "/events").json()) == 4
        for suffix in ("", "/events"):
            assert http.get("/v1/jobs/missing" + suffix).status_code == 404


def test_client(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("RESEARCHER_EXECUTION_HOME", str(tmp_path))
    (tmp_path / "token").write_text("example")
    requests = []

    def send(req, timeout):
        requests.append(req)
        return io.BytesIO(b'{"ok":true}')

    monkeypatch.setattr(client, "urlopen", send)
    for cmd in (
        "tasks",
        "jobs",
        "workers",
        "submit demo",
        "show abc",
        "events abc",
        "priority abc --priority 2",
        "cancel abc",
    ):
        monkeypatch.setattr(sys, "argv", ["cli", *cmd.split()])
        client.main()
        assert json.loads(capsys.readouterr().out)["ok"]
    assert requests[-2].full_url.endswith("priority?priority=2")
    assert json.loads(requests[3].data)["task"] == "demo"


@pytest.fixture
def spec(tmp_path):
    return dict(
        job_id="abc",
        job_dir=str(tmp_path / "jobs"),
        plugin_name="test",
        logger_prefixes=["core"],
        task_path="core.plugins.framework_tasks.run_tests",
        python=sys.executable,
        timeout=60,
        payload=dict(cmd=[sys.executable, "-c", "print(123)"]),
    )


@pytest.mark.parametrize("runner", ["sync", "local_process"])
def test_real_worker(spec, runner):
    profile = {"execution": {"runner": runner, "poll_interval_seconds": 0.1}}
    result = execution.run_task(spec, profile, "test")
    assert result["output"].strip() == "123"
    if runner == "sync":
        job = execution.submit_task(spec, profile, "test")
        assert execution.read_task_result(execution.check_task(job, profile, "test")) == result
        spec["task_path"] = "invalid"
        assert execution.submit_task(spec, profile, "test")["status"] == "failed"


@pytest.mark.parametrize("stage", [True, False])
def test_worker_status(stage):
    payload = dict(cmd=[sys.executable, "-c", "print('1 passed');raise SystemExit(2)"])
    if stage:
        payload.update(staged_files={"model.py": "print('ok')"}, env={"GENERATED_SCRIPT_PATH": "model.py"})
    assert framework_tasks.run_tests(payload)["output"].startswith("FAILED")
    with pytest.raises(ValueError):
        framework_tasks.run_tests(dict(staged_files={"../outside": "invalid"}))


def test_durable_worker(spec, monkeypatch, tmp_path):
    root = tmp_path / "work"
    root.mkdir()
    monkeypatch.setattr(jobs, "setup_logging", Mock())
    monkeypatch.setattr(jobs, "setup_plugin_file_logging", Mock())
    payload = spec.pop("payload")
    jobs._write_json(root / "job.json", spec)
    jobs._write_json(root / "payload.json", payload)
    jobs.run_job(str(root))
    assert jobs._read_json(root / "status.json")["status"] == "succeeded"
    jobs._write_json(root / "job.json", {**spec, "task_path": "invalid"})
    with pytest.raises(ValueError):
        jobs.run_job(str(root))
    assert jobs._read_json(root / "status.json")["status"] == "failed"
    with pytest.raises(TypeError):
        task_runner.load_callable("core.plugins.job_runner.log")


def test_remote_status_sync(spec, monkeypatch):
    ray = Mock()
    store = jobs._ResearchJobStore()
    actor = ray.get_actor.return_value
    actor.upsert.remote.side_effect = store.upsert
    actor.get.remote.side_effect = store.get
    ray.get.side_effect = lambda x: x
    monkeypatch.setattr(jobs, "_ensure_ray", lambda cfg: ray)
    runner = jobs.get_runner("ray")
    job = runner.submit(spec)
    assert job["status"] == "submitted"
    store.upsert("abc", {**job, "status": "succeeded", "result": {"ok": True}})
    assert runner.check(job)["status"] == "succeeded"
    ray.get_actor.side_effect = RuntimeError("offline")
    assert runner.check(job)["status"] == "succeeded"
    with pytest.raises(ValueError):
        jobs.get_runner("invalid")
