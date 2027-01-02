import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from researcher.publications import Feed, InvalidCursor, Publisher, record


def state(id, phase="ready"):
    return record("state", id, {"phase": phase}, locator=id)


class PublicationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "index.db"
        self.writer = Publisher(self.path, "lab", "study")
        self.feed = Feed(self.path)

    def test_sync(self):
        with self.assertRaises(LookupError):
            self.feed.describe()
        batch = [state("a"), state("b")]
        self.assertEqual(self.writer.publish(batch), 2)
        self.assertEqual(self.writer.publish(batch), 0)
        page = self.feed.snapshot(limit=1)
        self.writer.publish([state("b", "corrected"), state("c")], expected=2)
        with self.assertRaises(ValueError):
            self.writer.publish(batch, expected=2)
        last = self.feed.snapshot(page["next"])
        self.assertEqual(last["items"][0]["record"], batch[1])
        delta = self.feed.changes(last["checkpoint"], limit=1)
        self.assertIsNone(delta["checkpoint"])
        self.assertEqual(self.feed.changes(delta["next"])["items"][0]["id"], "c")
        self.assertEqual(self.feed.resolve("state", "b", 2)["record"], batch[1])
        self.assertEqual(self.feed.changes(last["checkpoint"], 1), delta)

    def test_revocation(self):
        self.writer.publish([state("a"), state("b")])
        page = self.feed.snapshot(limit=1)
        mark = self.feed.snapshot()["checkpoint"]
        self.writer.publish([state("b")], replace=True)
        self.assertEqual(self.feed.changes(mark)["items"][0]["operation"], "withdraw")
        with self.assertRaises(LookupError):
            self.feed.resolve("state", "a", 1)
        with self.assertRaises(InvalidCursor):
            self.feed.snapshot(page["next"])
        self.writer.publish([], revoke=True)
        with self.assertRaises(InvalidCursor):
            self.feed.changes(mark)

    def test_isolation(self):
        self.writer.publish([])
        other = Publisher(self.path.with_suffix(".other"), "lab", "other")
        other.publish([])
        with self.assertRaises(ValueError):
            Publisher(self.path, "lab", "other")
        for cursor in (other.snapshot()["checkpoint"], "!", None, "x" * 2049):
            with self.assertRaises(InvalidCursor):
                self.feed.changes(cursor)
        with self.assertRaises(ValueError):
            self.writer.publish([state("a"), state("a")])
        with self.assertRaises(ValueError):
            self.writer.publish([state("a"), {**state("b"), "fields": {"prompt": "private"}}])
        self.assertEqual(self.feed.snapshot()["items"], [])

    def test_coverage_and_binding(self):
        self.writer.publish([state("a")])
        self.assertIsNone(self.feed.describe()["last_complete_inventory"])
        self.writer.publish([state("a")], replace=True)
        checked = self.feed.snapshot()["last_complete_inventory"]
        self.assertIsNotNone(checked)
        self.writer.publish([state("a", "updated")])
        self.assertEqual(self.feed.describe()["last_complete_inventory"], checked)
        self.path.rename(self.path.with_suffix(".previous"))
        Publisher(self.path, "lab", "other").publish([state("private")])
        with self.assertRaises(ValueError):
            self.writer.publish([state("a")])
        with self.assertRaises(PermissionError):
            self.writer.snapshot()

    def test_invalid_publication(self):
        for fields in (
            {"metric": "m", "value": float("nan")},
            {"metric": "m", "value": 0, "uncertainty": -1},
            {"metric": "m", "value": True},
            {"metric": "m", "value": 2, "tracker": "t"},
        ):
            with self.assertRaises(ValueError):
                record("measurement", "m", fields, locator="r")
        with self.assertRaises(ValueError):
            self.writer.publish([state("a")], withdraw=[("state", "a")])
        self.writer.publish([state("a")])
        with self.assertRaises(InvalidCursor):
            self.feed.snapshot(self.feed.snapshot()["checkpoint"])
        with self.assertRaises(ValueError):
            self.feed.snapshot(limit=0)
