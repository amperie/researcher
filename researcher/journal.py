"""Campaign checkpoints. Keep the write lock across a single provider step."""
import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path


class CampaignJournal:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def writer(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=5, isolation_level=None)) as db:
            db.execute("CREATE TABLE IF NOT EXISTS evidence (step INTEGER PRIMARY KEY, campaign TEXT, state TEXT)")
            yield JournalWriter(db)

    def _read(self, sql):
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute(sql).fetchall()

    def steps(self):
        for i, raw in self._read("SELECT step,state FROM evidence ORDER BY step"):
            yield i, json.loads(raw)

    def trials(self):
        try:
            rows = self._read("""SELECT step,json_extract(state,'$._view.title'),
                json_type(state,'$._view.metrics') FROM evidence ORDER BY step""")
        except sqlite3.Error:
            return []
        return [(i, step, title) for i, (step, title, kind) in enumerate(rows) if kind == "object"]

    def profile(self):
        try:
            rows = self._read("""SELECT json_extract(state,'$._view.profile') FROM evidence
                WHERE json_type(state,'$._view.profile')='text' ORDER BY step LIMIT 1""")
            if rows and rows[0][0]:
                return rows[0][0]
        except sqlite3.Error:
            pass
        return "Campaign"


class JournalWriter:
    def __init__(self, db):
        self._db = db

    def run_id(self):
        self._db.execute("CREATE TABLE IF NOT EXISTS identity (id INTEGER PRIMARY KEY, run TEXT)")
        self._db.execute("INSERT OR IGNORE INTO identity VALUES (1,lower(hex(randomblob(16))))")
        return self._db.execute("SELECT run FROM identity WHERE id=1").fetchone()[0]

    def resume(self, key, initial):
        self._db.execute("BEGIN IMMEDIATE")
        row = self._db.execute("SELECT step,campaign,state FROM evidence ORDER BY step DESC LIMIT 1").fetchone()
        if row and row[1] != key:
            raise ValueError("Checkpoint belongs to a different campaign")
        return (row[0], json.loads(row[2])) if row else (0, initial)

    def append(self, step, key, encoded):
        self._db.execute("INSERT INTO evidence VALUES (?,?,?)", (step, key, encoded))
        self._db.commit()
