import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import mongomock

from researcher import run
from researcher.publication_sources import journal_records, scientific_records
from researcher.publications import Publisher


class SourceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = Publisher(self.root / "store.db", "lab", "sample")

    def test_scientific(self):
        col = mongomock.MongoClient().db.states
        col.insert_many(
            [
                {
                    "profile": "allowed",
                    "phase": "complete",
                    "campaign": "c",
                    "mlflow": {"local": "r"},
                    "metrics": {"test.score": 0.7, "private": 42},
                    "prompt": "private",
                },
                {"profile": "other", "phase": "private"},
            ]
        )

        def rows():
            return scientific_records(col, "local", {"test.score": {"unit": "ratio"}}, profile="allowed")

        self.assertEqual(self.store.publish(rows()), 4)
        mark = self.store.snapshot()
        self.assertNotIn("private", json.dumps(mark))
        self.assertEqual(self.store.publish(rows()), 0)
        mark = self.store.snapshot()
        col.insert_one({"profile": "allowed", "campaign": "bad"})
        with self.assertRaises(KeyError):
            self.store.publish(rows(), replace=True)
        self.assertEqual(self.store.snapshot(), mark)
        with self.assertRaises(ValueError):
            list(scientific_records(col, "local", {}))

    def test_resume(self):
        journal = self.root / "trial.db"

        def refresh():
            return self.store.publish(
                journal_records(journal, "campaign", "run", {"linear": {"unit": "MAE"}})
            )

        run("examples/mae.json", journal, limit=1)
        self.assertEqual(refresh(), 4)
        old = self.store.snapshot()
        run("examples/mae.json", journal)
        self.assertGreater(refresh(), 0)
        self.assertEqual(refresh(), 0)
        self.assertNotIn("constant", json.dumps(self.store.snapshot()))
        self.assertTrue(
            all(x["kind"] in ("state", "measurement") for x in self.store.changes(old["checkpoint"])["items"])
        )

    def test_curated_cli(self):
        import sys
        from unittest.mock import patch

        from jsonschema import Draft202012Validator

        from researcher import schema
        from researcher.publication_sources import main
        from researcher.publications import record

        path = self.root / "records.json"
        cfg = self.root / "refresh.json"
        cfg.write_text(
            json.dumps(
                {
                    "path": str(self.store.path),
                    "instance": "lab",
                    "dataset": "sample",
                    "source": {"kind": "curated", "path": str(path)},
                }
            )
        )
        entries = [
            record("artifact", "a", {"digest": "abc"}, locator="ref"),
            record(
                "hypothesis",
                "h",
                {"statement": "A proposed explanation"},
                locator="source",
                status="proposed",
                links=[{"kind": "artifact", "id": "a", "relation": "cites"}],
            ),
        ]
        validator = Draft202012Validator(schema("publication-v1"))
        path.write_text(json.dumps(entries))
        with patch.object(sys, "argv", ["refresh", str(cfg)]):
            main()
            page = self.store.snapshot()
            for event in page["items"]:
                validator.validate(event)
            path.write_text("[]")
            main()
            self.assertEqual(self.store.snapshot()["items"], page["items"])
            sys.argv.append("--complete")
            main()
            removed = self.store.changes(page["checkpoint"])["items"]
            self.assertEqual(len(removed), 2)
            for event in removed:
                validator.validate(event)

    def test_enrolled_collection(self):
        from unittest.mock import patch

        from researcher.publication_sources import inventory

        source = {
            "kind": "scientific",
            "database": "lab",
            "collection": "states",
            "dedicated": True,
            "uri_env": "PUBLICATION_TEST_URI",
            "tracker": "local",
            "metrics": {},
        }
        client = mongomock.MongoClient()
        client.lab.states.insert_one({"phase": "ready", "campaign": "a", "prompt": "excluded"})
        with (
            patch("pymongo.MongoClient", return_value=client),
            patch.dict("os.environ", PUBLICATION_TEST_URI="test"),
        ):
            self.assertEqual(self.store.publish(inventory(source)), 2)
            with self.assertRaises(ValueError):
                self.store.publish(inventory({**source, "collection": "absent"}), replace=True)
        self.assertEqual(len(self.store.snapshot()["items"]), 2)
