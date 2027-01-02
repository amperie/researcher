import hashlib
import json
import secrets

import pytest
from fastapi.testclient import TestClient

from researcher.publications import Client, Publisher, record
from web.publications import create_app


@pytest.fixture
def service(tmp_path):
    index = tmp_path / "pub.db"
    writer = Publisher(index, "local", "sample")
    writer.publish([])
    token = secrets.token_urlsafe()
    config = tmp_path / "grants.json"
    grant = {
        "path": str(index),
        "instance": "local",
        "dataset": "sample",
        "generation": writer.describe()["generation"],
        "sha256": hashlib.sha256(token.encode()).hexdigest(),
    }
    config.write_text(json.dumps({"grants": [grant]}))
    return writer, config, token, create_app(config)


def test_grants(service):
    writer, config, token, app = service
    client = TestClient(app)
    base = "/v1/publications/"
    assert client.get(base + "snapshot").status_code == 401
    client.headers["Authorization"] = "Bearer " + token
    assert client.get(base + "describe").json() == writer.describe()
    assert client.get(base + "changes?cursor=bad").status_code == 409
    assert client.get(base + "snapshot?limit=201").status_code == 422
    assert client.get(base + "snapshot").headers["cache-control"] == "private, no-store"
    assert client.post(base + "snapshot").status_code == 405
    assert client.get("/api/runs").status_code == 404
    config.write_text(config.read_text().replace("sample", "wrong"))
    assert client.get(base + "snapshot").status_code == 503
    config.write_text('{"grants":[]}')
    assert client.get(base + "snapshot").status_code == 403
    config.write_text("{")
    assert client.get(base + "snapshot").status_code == 503


def test_protocol(service):
    writer, _, token, app = service
    client = TestClient(app, headers={"Authorization": "Bearer " + token})
    base = "/v1/publications/"
    checkpoint = client.get(base + "snapshot").json()["checkpoint"]
    writer.publish([record("finding", "a", {"statement": "Observation"}, locator="source")])
    page = client.get(base + "changes", params={"cursor": checkpoint})
    assert page.json() == writer.changes(checkpoint)
    path = base + "resolve?kind=finding&id=a&revision=1"
    assert client.get(path).json() == writer.resolve("finding", "a", 1)
    writer.publish([], withdraw=[("finding", "a")])
    assert client.get(path).status_code == 404
    with pytest.raises(ValueError):
        Client("http://example.org", token)


def test_wire_end_to_end(service, tmp_path):
    import socket
    import threading
    import time

    import uvicorn

    from researcher import inspect_campaign, run, validate_provider
    from researcher.publication_sources import journal_records
    from researcher.publications import InvalidCursor

    writer, config, token, app = service
    journal = tmp_path / "journal.db"
    validate_provider("examples/provider.json", required_methods=["evaluate"])
    campaign = inspect_campaign("examples/mae.json", strict=True)

    def refresh():
        return writer.publish(journal_records(journal, campaign.key, "trial", {"linear": {"unit": "MAE"}}))

    run("examples/mae.json", journal, limit=1)
    assert refresh() == 4
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False, ws="none"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.01)
            assert server.started
            api = Client(f"http://127.0.0.1:{sock.getsockname()[1]}", token)
            assert api.describe() == writer.describe()
            first = api.snapshot(limit=2)
            run("examples/mae.json", journal)
            assert refresh() > 0
            assert refresh() == 0
            last = api.snapshot(first["next"], 2)
            assert last["complete"]
            initial = first["items"] + last["items"]
            delta = api.changes(last["checkpoint"])
            assert initial + delta["items"] == api.snapshot()["items"]
            obs = next(e for e in initial if e["kind"] == "measurement")
            obj = obs["record"]
            corrected = {**obj, "fields": {**obj["fields"], "value": 0.5}}
            writer.publish([corrected])
            update = api.changes(delta["checkpoint"])
            assert update["items"][0]["record"] == corrected
            assert api.resolve(obs["kind"], obs["id"], obs["revision"]) == obs
            writer.publish([], withdraw=[(obs["kind"], obs["id"])])
            assert api.changes(update["checkpoint"])["items"][0]["operation"] == "withdraw"
            with pytest.raises(LookupError):
                api.resolve(obs["kind"], obs["id"], obs["revision"])
            with pytest.raises(InvalidCursor):
                api.changes("bad")
            config.write_text('{"grants":[]}')
            with pytest.raises(PermissionError):
                api.snapshot()
        finally:
            server.should_exit = True
            thread.join(10)
            assert not thread.is_alive()
