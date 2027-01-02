"""Storage adapter for the publication journal and approved scientific source."""

import base64
import hmac
import json
import os
import secrets
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from .publication_contract import (
    FIELDS,
    VERSION,
    InvalidCursor,
    _json,
    _key,
    _now,
    record,
)

StorageError = sqlite3.Error


@contextmanager
def scientific_collection(source):
    from pymongo import MongoClient

    uri = os.environ[source.pop("uri_env")]
    with MongoClient(uri, serverSelectionTimeoutMS=5000, timeoutMS=30000) as client:
        db = client[source.pop("database")]
        name = source.pop("collection")
        if name not in db.list_collection_names(filter={"name": name}):
            raise ValueError("Missing collection")
        yield db[name]


class Feed:
    """Read-only, single-dataset SDK. Use the HTTP client outside the trust boundary."""

    def __init__(self, path, *, binding=None):
        self.binding = binding
        self.path = Path(path).resolve()

    @contextmanager
    def _read(self):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            meta = db.execute(
                "SELECT instance,dataset,generation,secret,checked,policy,epoch,inventory FROM settings"
            ).fetchone()
            if not meta or not meta[4]:
                raise LookupError("No completed publication")
            if self.binding and tuple(meta[:3]) != self.binding:
                raise PermissionError("Publication binding changed")
            yield db, meta

    def describe(self):
        with self._read() as (_, m):
            return {
                "version": VERSION,
                "instance": m[0],
                "dataset": m[1],
                "generation": m[2],
                "checked": m[4],
                "last_complete_inventory": m[7],
                "policy": m[5],
                "fields": {k: v.split() for k, v in FIELDS.items()},
                "operations": ["snapshot", "changes", "resolve"],
                "schema": "publication-v1",
                "history": "until withdrawal",
            }

    @staticmethod
    def _token(m, op, pos, high):
        raw = _json([*m[:3], m[5], m[6] if op == "snapshot" else 0, op, pos, high]).encode()
        return base64.urlsafe_b64encode(hmac.digest(m[3], raw, "sha256") + raw).decode()

    @staticmethod
    def _decode(m, op, token):
        try:
            if not isinstance(token, str) or len(token) > 2048:
                raise ValueError
            raw = base64.b64decode(token, altchars=b"-_", validate=True)
            if not hmac.compare_digest(raw[:32], hmac.digest(m[3], raw[32:], "sha256")):
                raise ValueError
            data = json.loads(raw[32:])
            if data[:-2] != [*m[:3], m[5], m[6] if op == "snapshot" else 0, op]:
                raise ValueError
            return data[-2:]
        except ValueError:
            raise InvalidCursor("Restart snapshot") from None

    @staticmethod
    def _event(m, row):
        rev, kind, ident, observed, body = row
        return {
            "version": VERSION,
            "instance": m[0],
            "dataset": m[1],
            "policy": m[5],
            "event_id": f"{m[2]}:{rev}",
            "revision": rev,
            "observed": observed,
            "operation": "upsert" if body else "withdraw",
            "kind": kind,
            "id": ident,
            "record": json.loads(body) if body else None,
        }

    def snapshot(self, cursor=None, limit=100):
        return self._page("snapshot", cursor, limit)

    def changes(self, cursor, limit=100):
        return self._page("changes", cursor, limit)

    def _page(self, op, cursor, limit):
        if type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("Invalid page size")
        with self._read() as (db, m):
            pos, high = (0, None) if op == "snapshot" and cursor is None else self._decode(m, op, cursor)
            if high is None:
                high = db.execute("SELECT coalesce(max(rev),0) FROM events").fetchone()[0]
            condition = ""
            args = [pos, high]
            if op == "snapshot":
                condition = """AND body IS NOT NULL AND rev IN
                    (SELECT max(rev) FROM events WHERE rev<=? GROUP BY kind,id)"""
                args.append(high)
            rows = db.execute(
                f"SELECT * FROM events WHERE rev>? AND rev<=? {condition} ORDER BY rev LIMIT ?",
                (*args, limit + 1),
            ).fetchall()
            more = len(rows) > limit
            return {
                "version": VERSION,
                "instance": m[0],
                "dataset": m[1],
                "generation": m[2],
                "policy": m[5],
                "items": [self._event(m, r) for r in rows[:limit]],
                "complete": not more,
                "next": self._token(m, op, rows[limit - 1][0], high) if more else None,
                "checkpoint": None if more else self._token(m, "changes", high, None),
                "watermark": high,
                "checked": m[4],
                "last_complete_inventory": m[7],
            }

    def resolve(self, kind, id, revision):
        if type(revision) is not int or not 0 < revision < 2**63:
            raise LookupError("Invalid revision")
        with self._read() as (db, m):
            row = db.execute(
                "SELECT * FROM events WHERE kind=? AND id=? AND rev=? AND body IS NOT NULL",
                (kind, id, revision),
            ).fetchone()
            if row is None:
                raise LookupError("Unavailable revision")
            return self._event(m, row)


class Publisher(Feed):
    """Local producer only. Never expose write operations in the read API."""

    def __init__(self, path, instance, dataset):
        super().__init__(path)
        binding = (_key(instance), _key(dataset))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS settings(singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                    instance TEXT,dataset TEXT,generation TEXT,secret BLOB,checked TEXT,policy INTEGER,epoch INTEGER,inventory TEXT);
                CREATE TABLE IF NOT EXISTS events(rev INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT,id TEXT,observed TEXT,body TEXT);
                CREATE INDEX IF NOT EXISTS identity ON events(kind,id,rev);
            """)
            db.execute(
                "INSERT OR IGNORE INTO settings VALUES(1,?,?,?,?,NULL,1,0,NULL)",
                (*binding, secrets.token_hex(16), secrets.token_bytes(32)),
            )
            self.binding = db.execute("SELECT instance,dataset,generation FROM settings").fetchone()
            if self.binding[:2] != binding:
                raise ValueError("Different publication binding")

    def watermark(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT coalesce(max(rev),0) FROM events").fetchone()[0]

    def publish(self, records, *, withdraw=(), replace=False, revoke=False, expected=None):
        """One atomic batch. Replace only with a verified complete inventory."""
        incoming = {}
        for item in records:
            valid = record(**item)
            key = valid["kind"], valid["id"]
            if key in incoming:
                raise ValueError("Duplicate identity")
            incoming[key] = _json(valid)
        removed = {tuple(key) for key in withdraw}
        if incoming.keys() & removed or any(k not in FIELDS or not _key(i) for k, i in removed):
            raise ValueError("Invalid withdrawal")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT instance,dataset,generation FROM settings").fetchone() != self.binding:
                raise ValueError("Publication index replaced")
            if (
                expected is not None
                and expected != db.execute("SELECT coalesce(max(rev),0) FROM events").fetchone()[0]
            ):
                raise ValueError("Stale publication batch")
            current = {
                (k, i): b
                for k, i, b in db.execute("""SELECT kind,id,body FROM events
                WHERE rev IN (SELECT max(rev) FROM events GROUP BY kind,id) AND body IS NOT NULL""")
            }
            if replace:
                removed.update(current.keys() - incoming.keys())
            now = _now()
            changes = [(k, i, now, b) for (k, i), b in sorted(incoming.items()) if current.get((k, i)) != b]
            for k, i in sorted(removed & current.keys()):
                db.execute("DELETE FROM events WHERE kind=? AND id=?", (k, i))
                changes.append((k, i, now, None))
            db.executemany("INSERT INTO events(kind,id,observed,body) VALUES(?,?,?,?)", changes)
            db.execute(
                "UPDATE settings SET checked=?, policy=policy+?, epoch=epoch+?, inventory=coalesce(?,inventory)",
                (now, int(bool(revoke)), int(bool(removed & current.keys())), now if replace else None),
            )
            return len(changes)
