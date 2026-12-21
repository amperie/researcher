import json
import tempfile
import unittest
from pathlib import Path
from researcher import Plugin, run


class Protocol(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.manifest = self.root / "provider.json"
        self.script = self.root / "worker.py"
        self.spec = dict(api="researcher/1", command=["{python}", "worker.py"], methods=["step"])
        self.manifest.write_text(json.dumps(self.spec))
        self.script.write_text('import json,sys; print(json.dumps(dict(api="researcher/1",result={"done":True})))')
        self.campaign = self.root / "run.json"
        self.campaign.write_text(json.dumps(dict(api="researcher/1", providers={"p":"provider.json"},
            steps=[dict(provider="p", method="step")]*2)))
        self.db = self.root / "test.db"

    def test_resume(self):
        self.assertTrue(run(self.campaign, self.db, limit=1)["done"])
        self.assertTrue(run(self.campaign, self.db)["done"])
        self.script.unlink()
        self.assertTrue(run(self.campaign, self.db)["done"])
        self.manifest.write_text(json.dumps(dict(self.spec, timeout=90)))
        with self.assertRaises(ValueError):
            run(self.campaign, self.db)

    def test_contract(self):
        with self.assertRaises(ValueError):
            Plugin(self.manifest).call("unknown")
        for change in [dict(command="sh"), dict(methods=[]), dict(api="old"), dict(timeout=-1), dict(methods=["a","a"]), dict(timeout=True)]:
            self.manifest.write_text(json.dumps(dict(self.spec, **change)))
            with self.assertRaises(ValueError):
                Plugin(self.manifest)

    def test_failure_recovery(self):
        original = self.script.read_text()
        for code in ['raise SystemExit(1)', 'print("{}")', 'print("bad")']:
            self.script.write_text(code)
            with self.assertRaises((RuntimeError, ValueError)):
                run(self.campaign, self.db)
        self.script.write_text(original)
        self.assertTrue(run(self.campaign, self.db)["done"])

    def test_concurrent(self):
        import sqlite3
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: run(self.campaign, self.db), range(2)))
        self.assertEqual(results, [{"done": True}]*2)
        with sqlite3.connect(self.db) as con:
            self.assertEqual(con.execute("SELECT count(*) FROM evidence").fetchone()[0], 2)
        con.close()

    def test_invalid_last_step_prevents_start(self):
        spec = json.loads(self.campaign.read_text())
        spec["steps"][-1]["method"] = "absent"
        self.campaign.write_text(json.dumps(spec))
        with self.assertRaises(ValueError):
            run(self.campaign, self.db)
        self.assertFalse(self.db.exists())
