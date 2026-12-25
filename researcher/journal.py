"""Campaign checkpoints: short, fenced reservations around external calls."""
import json
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4


LEASE_SECONDS = 60
WAIT_SECONDS = 300


class CampaignBusy(RuntimeError):
    """Another caller owns the current step; retry later."""


class CampaignRecoveryRequired(RuntimeError):
    """A worker disappeared with an uncommitted step; external effects are unknown."""


@contextmanager
def _transaction(db):
    try:
        db.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as exc:
        if "locked" in str(exc) or "busy" in str(exc):
            raise CampaignBusy("Journal database busy; retry after the competing writer releases its lock") from exc
        raise
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


class CampaignJournal:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def writer(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=5, isolation_level=None)) as db:
            with _transaction(db):
                db.execute("CREATE TABLE IF NOT EXISTS evidence (step INTEGER PRIMARY KEY, campaign TEXT, state TEXT)")
                db.execute("CREATE TABLE IF NOT EXISTS journal_contract (id INTEGER PRIMARY KEY CHECK(id=1), campaign TEXT NOT NULL, version INTEGER NOT NULL)")
                db.execute("CREATE TABLE IF NOT EXISTS reservation (id INTEGER PRIMARY KEY CHECK(id=1), step INTEGER NOT NULL, campaign TEXT NOT NULL, token TEXT NOT NULL, expires REAL NOT NULL)")
                db.execute("CREATE TABLE IF NOT EXISTS reproducibility (attempt TEXT PRIMARY KEY, step INTEGER NOT NULL, campaign TEXT NOT NULL, status TEXT NOT NULL, manifest TEXT NOT NULL)")
                db.execute("CREATE TABLE IF NOT EXISTS reproducibility_trials (attempt TEXT NOT NULL, trial_index INTEGER NOT NULL, manifest TEXT NOT NULL, PRIMARY KEY(attempt,trial_index))")
            writer = JournalWriter(db, self.path)
            try:
                yield writer
            except Exception:
                # Preserve the v1 retry after a reported provider failure. A failed
                # append is uncertain and deliberately leaves its reservation intact.
                writer.close(release=not writer.uncertain)
                raise
            except BaseException:
                writer.close(release=False)
                raise
            else:
                writer.close(release=not writer.uncertain)

    def snapshot(self):
        """Read evidence and reservation in a single consistent read-only transaction."""
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            row = db.execute("SELECT step,state FROM evidence ORDER BY step DESC LIMIT 1").fetchone()
            table = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reservation'").fetchone()
            reservation = db.execute("SELECT step,campaign,expires,token FROM reservation WHERE id=1").fetchone() if table else None
            pending = None
            if reservation:
                step, campaign, expires, token = reservation
                pending = dict(step=step, campaign=campaign, expires=expires, expired=expires <= time.time(), reservation_id=token)
            return (row[0], json.loads(row[1]), pending) if row else (0, None, pending)

    def reproducibility(self):
        """Read versioned attempt manifests; historical journals return an empty list."""
        try:
            rows = self._read("SELECT step,attempt,status,manifest FROM reproducibility ORDER BY rowid")
        except sqlite3.OperationalError as exc:
            if "no such table" in str(exc):
                return []
            raise
        try:
            trials = self._read("SELECT attempt,trial_index,manifest FROM reproducibility_trials ORDER BY trial_index")
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc):
                raise
            trials = []
        grouped = {}
        for attempt, index, manifest in trials:
            grouped.setdefault(attempt, []).append({"trial_index": index, "manifest": json.loads(manifest)})
        return [{"step": step, "attempt_id": attempt, "status": status, "manifest": json.loads(manifest),
                 "trials": grouped.get(attempt, [])}
                for step, attempt, status, manifest in rows]

    def pending(self):
        """Inspect a reservation without creating or changing a journal."""
        try:
            rows = self._read("SELECT step,campaign,expires,token FROM reservation WHERE id=1")
        except sqlite3.OperationalError as exc:
            if "no such table" in str(exc):
                return None
            raise
        if rows:
            step, campaign, expires, token = rows[0]
            return dict(step=step, campaign=campaign, expires=expires, expired=expires <= time.time(), reservation_id=token)
        return None

    def allow_replay(self, step, campaign, *, reservation_id=None, confirm=False):
        """Operator acknowledgement after reconciling an expired step's side effects."""
        if confirm is not True or type(step) is not int or not reservation_id:
            raise ValueError("Explicit confirmation and the exact pending step are required")
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=rw", uri=True, isolation_level=None)) as db, _transaction(db):
            changed = db.execute("DELETE FROM reservation WHERE id=1 AND step=? AND campaign=? AND token=? AND expires<=?",
                                 (step, campaign, reservation_id, time.time())).rowcount
            if changed != 1:
                raise CampaignBusy("Reservation not expired or identity changed; inspect pending() again")

    def _read(self, sql):
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute(sql).fetchall()

    def steps(self):
        for i, raw in self._read("SELECT step,state FROM evidence ORDER BY step"):
            yield i, json.loads(raw)

    def trials(self, *, strict=False):
        try:
            rows = self._read("""SELECT step,json_extract(state,'$._view.title'),
                json_type(state,'$._view.metrics') FROM evidence ORDER BY step""")
        except sqlite3.Error:
            if strict:
                raise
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
    def __init__(self, db, path):
        self._db = db
        self._path = path
        self._token = None
        self._stop = None
        self._thread = None
        self.uncertain = False

    def run_id(self):
        with _transaction(self._db):
            self._db.execute("CREATE TABLE IF NOT EXISTS identity (id INTEGER PRIMARY KEY, run TEXT)")
            self._db.execute("INSERT OR IGNORE INTO identity VALUES (1,lower(hex(randomblob(16))))")
            return self._db.execute("SELECT run FROM identity WHERE id=1").fetchone()[0]

    def resume(self, key, initial, *, limit=None):
        if self._token is not None:
            raise RuntimeError("Current journal step has not been committed")
        deadline = time.monotonic() + WAIT_SECONDS
        while True:
            token = uuid4().hex
            with _transaction(self._db):
                row = self._db.execute("SELECT step,campaign,state FROM evidence ORDER BY step DESC LIMIT 1").fetchone()
                if row and row[1] != key:
                    raise ValueError("Checkpoint belongs to a different campaign")
                contract = self._db.execute("SELECT campaign,version FROM journal_contract WHERE id=1").fetchone()
                if contract and contract != (key, 1):
                    raise ValueError("Checkpoint belongs to a different campaign or unsupported journal version")
                index, state = (row[0], json.loads(row[2])) if row else (0, initial)
                if limit is not None and index >= limit:
                    return index, state
                self._db.execute("INSERT OR IGNORE INTO journal_contract VALUES (1,?,1)", (key,))
                held = self._db.execute("SELECT step,expires FROM reservation WHERE id=1").fetchone()
                if not held:
                    self._db.execute("INSERT INTO reservation VALUES (1,?,?,?,?)", (index + 1, key, token, time.time()+LEASE_SECONDS))
                elif held[1] <= time.time():
                    raise CampaignRecoveryRequired(f"Step {held[0]} has an expired reservation. Inspect journal.pending(); reconcile external effects before allow_replay().")
            if not held:
                self._token = token
                self._start_heartbeat(token)
                return index, state
            if time.monotonic() >= deadline:
                raise CampaignBusy(f"Campaign step {held[0]} is already in progress; retry later")
            time.sleep(.05)

    @property
    def reservation_id(self):
        return self._token

    def record_manifest(self, step, campaign, manifest, *, policy="annotate"):
        """Fence compatibility comparison and persist input evidence before effects."""
        from .reproducibility import resume_manifest
        with _transaction(self._db):
            matched = self._db.execute(
                "SELECT 1 FROM reservation WHERE token=? AND step=? AND campaign=? AND expires>?",
                (self._token, step, campaign, time.time())).fetchone()
            if not matched:
                raise CampaignRecoveryRequired("Step reservation changed before reproducibility preflight")
            row = self._db.execute(
                "SELECT step,manifest FROM reproducibility WHERE campaign=? ORDER BY rowid DESC LIMIT 1",
                (campaign,)).fetchone()
            fields = ("configuration", "repository", "providers", "environment", "protocol",
                      "implementation", "dataset", "model")
            if row and row[0] == step:
                fields += ("seeds",)
            manifest = resume_manifest(manifest, json.loads(row[1]) if row else None,
                                       policy=policy, fields=fields, legacy=step > 1 and row is None)
            self._db.execute("INSERT INTO reproducibility VALUES (?,?,?,?,?)",
                             (self._token, step, campaign, "running", json.dumps(manifest, sort_keys=True)))
        return manifest

    def _start_heartbeat(self, token):
        stop = self._stop = threading.Event()
        def heartbeat():
            with closing(sqlite3.connect(self._path, timeout=5, isolation_level=None)) as db:
                while not stop.wait(LEASE_SECONDS / 3):
                    try:
                        changed = db.execute("UPDATE reservation SET expires=? WHERE token=? AND expires>?",
                                             (time.time()+LEASE_SECONDS, token, time.time())).rowcount
                        if not changed:
                            break
                    except sqlite3.Error:
                        # Never recreate a lost lease; append checks the fence.
                        continue
        self._thread = threading.Thread(target=heartbeat, daemon=True)
        self._thread.start()

    def _stop_heartbeat(self):
        if self._stop is not None:
            self._stop.set()
            self._thread.join()
            self._stop = self._thread = None

    def append(self, step, key, encoded, *, manifest=None, trials=()):
        self.uncertain = True
        token = self._token
        with _transaction(self._db):
            matched = self._db.execute("SELECT 1 FROM reservation WHERE id=1 AND token=? AND step=? AND campaign=? AND expires>?",
                                       (token, step, key, time.time())).fetchone()
            if not matched:
                raise CampaignRecoveryRequired("Step reservation expired or changed; external result was not committed")
            self._db.execute("INSERT INTO evidence VALUES (?,?,?)", (step, key, encoded))
            if manifest is not None:
                changed = self._db.execute(
                    "UPDATE reproducibility SET status='completed', manifest=? WHERE attempt=? AND step=? AND campaign=?",
                    (json.dumps(manifest, sort_keys=True), token, step, key)).rowcount
                if changed != 1:
                    raise CampaignRecoveryRequired("Missing reserved reproducibility manifest")
                self._db.executemany("INSERT INTO reproducibility_trials VALUES (?,?,?)",
                                     ((token, index, json.dumps(item, sort_keys=True)) for index, item in enumerate(trials)))
            self._db.execute("DELETE FROM reservation WHERE token=?", (token,))
        self._stop_heartbeat()
        self._token = None
        self.uncertain = False

    def close(self, *, release):
        self._stop_heartbeat()
        if self._token is not None:
            with _transaction(self._db):
                self._db.execute("UPDATE reproducibility SET status=? WHERE attempt=? AND status='running'",
                                 ("failed" if release else "unknown", self._token))
                if release:
                    self._db.execute("DELETE FROM reservation WHERE token=?", (self._token,))
        self._token = None
