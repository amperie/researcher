"""Failure injection and compatibility checks for durable checkpoints and reservations."""
import json
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from researcher import run
from researcher.execution.queue import Queue
from researcher.journal import CampaignJournal


def test_two_runs_do_not_overwrite_checkpoint(tmp_path, monkeypatch):
    import main
    from core.graph import builder
    monkeypatch.setattr(builder, "dev_path", lambda *p: tmp_path.joinpath(*p))
    monkeypatch.setattr(main, "dev_path", lambda *p: tmp_path.joinpath(*p))
    monkeypatch.setitem(builder.STEP_REGISTRY, "research", lambda s, p: {"research_summary": s["research_direction"]})
    monkeypatch.setitem(builder.STEP_REGISTRY, "ideate", lambda s, p: {"ideas": []})
    profile = {"name":"demo", "pipeline":{"steps":["research", "ideate"]}}
    graph = builder.build_graph(profile)
    first = graph.invoke({"research_direction":"first"})
    folder = tmp_path / "state/demo"
    # A single scoped run still supports legacy automatic resume.
    assert main._load_resume_snapshot("demo", profile, "ideate", "auto")["research_direction"] == "first"
    second = graph.invoke({"research_direction":"second"})
    assert first["checkpoint_run_id"] != second["checkpoint_run_id"]
    first_file = folder / "runs" / first["checkpoint_run_id"] / "after_research.json"
    assert main._load_resume_snapshot("demo", profile, "ideate", str(first_file))["research_direction"] == "first"
    assert json.loads((folder / "after_research.json").read_text())["research_direction"] == "first"
    with pytest.raises(ValueError, match="Ambiguous"):
        main._load_resume_snapshot("demo", profile, "ideate", "auto")
    saved = json.loads(first_file.read_text())
    saved["research_direction"] = "tampered"
    first_file.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match="checksum"):
        main._load_resume_snapshot("demo", profile, "ideate", str(first_file))


def test_slow_concurrent_sdk_no_db_write_lock(tmp_path):
    (tmp_path / "provider.json").write_text(json.dumps(dict(api="researcher/1", command=["{python}", "worker.py"], methods=["go"])))
    (tmp_path / "worker.py").write_text('''import time,json,sys
from pathlib import Path
q=json.load(sys.stdin)
with Path('calls').open('a') as f:f.write(str(q['params']['step'])+'\\n')
time.sleep(6)
print(json.dumps(dict(api='researcher/1',result={'done':True})))''')
    spec = tmp_path / "campaign.json"
    spec.write_text(json.dumps(dict(api="researcher/1", providers={"p":"provider.json"},steps=[dict(provider="p",method="go")])))
    db = tmp_path / "journal.db"
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(run, spec, db)
        deadline = time.monotonic() + 5
        while not (tmp_path / "calls").exists():
            assert time.monotonic() < deadline
            time.sleep(.02)
        with sqlite3.connect(db, timeout=.25) as writer:
            writer.execute("BEGIN IMMEDIATE")
        second = pool.submit(run, spec, db)
        assert first.result() == second.result() == {"done": True}
    assert (tmp_path / "calls").read_text().splitlines() == ["0"]


def test_slow_eligibility_does_not_block_cancel(tmp_path):
    q = Queue(tmp_path / "queue.db")
    request = dict(request_id="a", priority=0, task="sample", retries=0)
    job = q.submit(request, ["run"])["id"]
    entered = threading.Event()
    release = threading.Event()
    def accepts(record):
        entered.set()
        assert release.wait(5)
        return True
    with ThreadPoolExecutor(2) as pool:
        future = pool.submit(q.claim, "worker", "host", accepts)
        assert entered.wait(2)
        try:
            cancel = pool.submit(q.change, job, "cancel")
            assert cancel.result(timeout=1)["state"] == "cancelled"
        finally:
            release.set()
        assert future.result() is None


def test_expired_reservation_fenced_and_recovery(tmp_path, monkeypatch):
    from researcher.journal import CampaignRecoveryRequired, CampaignBusy
    db = tmp_path / "journal.db"
    journal = CampaignJournal(db)
    with pytest.raises(CampaignRecoveryRequired, match="not committed"):
        with journal.writer() as writer:
            assert writer.resume("campaign", {}) == (0, {})
            with sqlite3.connect(db) as conn:
                conn.execute("UPDATE reservation SET expires=0")
            writer.append(1, "campaign", "{}")
    assert journal.pending()["expired"] and journal.pending()["step"] == 1
    with journal.writer() as writer, pytest.raises(CampaignRecoveryRequired, match="expired reservation"):
        writer.resume("campaign", {})
    with pytest.raises(ValueError, match="confirmation"):
        journal.allow_replay(1, "campaign")
    with pytest.raises(CampaignBusy):
        journal.allow_replay(2, "campaign", reservation_id=journal.pending()["reservation_id"], confirm=True)
    journal.allow_replay(1, "campaign", reservation_id=journal.pending()["reservation_id"], confirm=True)
    assert journal.pending() is None
    with journal.writer() as writer:
        writer.resume("campaign", {})
        writer.append(1, "campaign", '{"success":true}')
    assert list(journal.steps()) == [(1, {"success": True})]


def test_migrate_legacy_journal_and_bound_wait(tmp_path, monkeypatch):
    from researcher import journal as module
    db = tmp_path / "legacy.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE evidence(step INTEGER PRIMARY KEY,campaign TEXT,state TEXT)")
        conn.execute("INSERT INTO evidence VALUES (1,'key','{\"a\":1}')")
    journal = CampaignJournal(db)
    assert journal.pending() is None
    monkeypatch.setattr(module, "WAIT_SECONDS", .05)
    with journal.writer() as owner:
        assert owner.resume("key", {}) == (1, {"a":1})
        with journal.writer() as other:
            with pytest.raises(module.CampaignBusy, match="progress"):
                other.resume("key", {})
            with pytest.raises(ValueError, match="different campaign"):
                other.resume("other", {})
        owner.append(2,"key",'{"a":2}')
    assert list(journal.steps()) == [(1,{"a":1}),(2,{"a":2})]


def test_heartbeat_renews_and_stale_token_cannot_write(tmp_path, monkeypatch):
    from researcher import journal as module
    monkeypatch.setattr(module, "LEASE_SECONDS", .3)
    journal = CampaignJournal(tmp_path / "journal.db")
    with pytest.raises(module.CampaignRecoveryRequired):
        with journal.writer() as owner:
            owner.resume("key", {})
            first = journal.pending()["expires"]
            deadline = time.monotonic() + 2
            while journal.pending()["expires"] <= first:
                assert time.monotonic() < deadline
                time.sleep(.02)
            # Simulate a fenced ownership change, not just expiration.
            with sqlite3.connect(journal.path) as conn:
                conn.execute("UPDATE reservation SET token='another-owner'")
            owner.append(1, "key", "{}")
    assert not list(journal.steps()) and journal.pending() is not None


def test_legacy_snapshot_and_explicit_mismatch(tmp_path):
    from core.graph import checkpoints
    folder = tmp_path / "profile"
    folder.mkdir()
    legacy = folder / "after_research.json"
    legacy.write_text('{"legacy":true}')
    assert checkpoints.resolve(folder, "research") == legacy
    state = checkpoints.begin({})
    path = checkpoints.write(folder, "research", {**state, "value": 1})
    assert json.loads(legacy.read_text()) == {"legacy": True}
    assert len(list((path.parent / "attempts/research").glob("*.json"))) == 1
    checkpoints.write(folder, "research", {**state, "value": 2})
    assert len(list((path.parent / "attempts/research").glob("*.json"))) == 2
    with pytest.raises(ValueError, match="Ambiguous"):
        checkpoints.resolve(folder, "research")
    with pytest.raises(ValueError, match="profile"):
        checkpoints.verify(json.loads(path.read_text()), "wrong", path)
    with pytest.raises(ValueError, match="stage"):
        checkpoints.verify(json.loads(path.read_text()), folder.name, path, "ideate")
    with pytest.raises(ValueError, match="run identity"):
        checkpoints.verify({}, folder.name, path)


def test_concurrent_claims_and_stale_worker(tmp_path):
    from researcher.execution.queue import Conflict
    q = Queue(tmp_path / "queue.db")
    req = dict(request_id="one",priority=0,task="sample",retries=0)
    q.submit(req, ["work"])
    barrier = threading.Barrier(2)
    def understands(_):
        barrier.wait(timeout=3)
        return True
    with ThreadPoolExecutor(2) as pool:
        a=pool.submit(q.claim,"a","host",understands)
        b=pool.submit(q.claim,"b","host",understands)
        claims=[c for c in (a.result(),b.result()) if c]
    assert len(claims)==1
    q.recover()
    with pytest.raises(Conflict, match="Expired"):
        q.finish(claims[0],True,"late result")


def test_provider_timeout_requires_reconciliation(tmp_path):
    from subprocess import TimeoutExpired
    from researcher.journal import CampaignBusy, CampaignRecoveryRequired
    (tmp_path/"p.json").write_text(json.dumps(dict(api="researcher/1",command=["{python}","p.py"],methods=["go"],timeout=1)))
    (tmp_path/"p.py").write_text('import time; from pathlib import Path; Path("effects").open("a").write("effect\\n"); time.sleep(5)')
    spec=tmp_path/"run.json"
    spec.write_text(json.dumps(dict(api="researcher/1",providers={"p":"p.json"},steps=[dict(provider="p",method="go")])))
    db=tmp_path/"journal.db"
    with pytest.raises(TimeoutExpired):
        run(spec,db)
    journal=CampaignJournal(db)
    assert journal.pending() is not None
    # Simulate expiry without waiting a minute.
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE reservation SET expires=0")
    with pytest.raises(CampaignRecoveryRequired):
        run(spec,db)
    assert (tmp_path/"effects").read_text() == "effect\n"
    with pytest.raises(CampaignBusy):
        journal.allow_replay(1, journal.pending()["campaign"], reservation_id="stale",confirm=True)


def test_checkpoint_markers_filename_and_navigator(tmp_path):
    from core.graph import checkpoints
    from navigator.archive import collect
    folder=tmp_path/"dev/state/example"
    first = checkpoints.begin({})
    second = checkpoints.begin({})
    path=checkpoints.write(folder,"research",{**first,"research_direction":"one","research_summary":"first"})
    saved=json.loads(path.read_text())
    checkpoints.write(folder,"research",{**second,"research_direction":"two","research_summary":"second"})
    with pytest.raises(ValueError, match="filename"):
        checkpoints.verify(saved,"example",path.with_name("after_ideate.json"))
    saved.pop("checkpoint_schema")
    with pytest.raises(ValueError, match="schema"):
        checkpoints.verify(saved,"example",folder/"after_research.json")
    families, _ = collect(root=tmp_path, mongo=False)
    assert {f["title"] for f in families.values()} == {"one", "two"}


def test_interleaved_history_grouped_and_alias_owner(tmp_path, monkeypatch):
    from core.graph import checkpoints
    from web.progress import timeline
    folder=tmp_path/"profile"
    a=checkpoints.begin({})
    b=checkpoints.begin({})
    checkpoints.write(folder,"research",a)
    checkpoints.write(folder,"ideate",b)
    assert not (folder/"after_ideate.json").exists()
    checkpoints.write(folder,"ideate",a)
    assert json.loads((folder/"after_ideate.json").read_text())["checkpoint_run_id"]==a["checkpoint_run_id"]
    items=[]
    for stage,state in [("research",a),("research",b),("ideate",a),("ideate",b)]:
        items.append((None,"profile","topic",{"stage":stage,"state":state,"writes":[],"date":"today"}))
    assert [len(loop["steps"]) for loop in timeline("family",items)["loops"]]==[2,2]
    from researcher.storage import FileStore
    monkeypatch.setattr(FileStore,"link",lambda *args: (_ for _ in ()).throw(OSError("unsupported")))
    fresh=checkpoints.write(tmp_path/"other","research",a)
    assert fresh.exists()


def test_checkpoint_explicit_checksum(tmp_path):
    from core.graph import checkpoints
    path=checkpoints.write_explicit(tmp_path/"custom.json","research","demo",checkpoints.begin({}))
    payload=json.loads(path.read_text())
    checkpoints.verify(payload,"demo",path)
    payload["value"]=1
    with pytest.raises(ValueError,match="checksum"):
        checkpoints.verify(payload,"demo",path)


def test_zero_step_does_not_pin_empty_journal(tmp_path):
    journal=CampaignJournal(tmp_path/"db")
    with journal.writer() as writer:
        assert writer.resume("first",{},limit=0)==(0,{})
    with journal.writer() as writer:
        assert writer.resume("second",{},limit=1)==(0,{})
        writer.append(1,"second","{}")
