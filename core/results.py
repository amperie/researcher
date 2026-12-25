"""Profile-scoped experiment persistence and tracking."""
from contextlib import closing, contextmanager
import json
import sqlite3
from pathlib import Path
from typing import Any

import pymongo
from bson import ObjectId
from bson.json_util import dumps
from hashlib import sha256
from uuid import uuid4

from core.result_identity import scoped_result_key
from researcher.storage import FileStore

from configs.config import get_config


class HistoryUnavailable(RuntimeError):
    """A historical storage query could not finish."""


@contextmanager
def history_client():
    try:
        with pymongo.MongoClient(get_config().mongo_url, serverSelectionTimeoutMS=2500) as client:
            yield client
    except pymongo.errors.PyMongoError as exc:
        raise HistoryUnavailable("Historical Mongo query failed") from exc


def _source_hash(doc, profile):
    excluded = {"inserted_at", "mlflow_run_id", "checkpoint_run_id",
                "tracking_projection", "tracking_target", "record_id", "_id", "source_hash",
                "framework_reproducibility"}
    evidence = {**{k: v for k, v in doc.items() if k not in excluded}, "profile": profile}
    return sha256(dumps(evidence, sort_keys=True).encode()).hexdigest()


def tracking_target(uri, experiment):
    """Bind a projection to its configured destination without storing the URI."""
    return sha256(json.dumps([str(uri), str(experiment)], separators=(",", ":")).encode()).hexdigest()


class ExperimentStore:
    def __init__(self, profile):
        self.name = profile["name"]
        self.storage = profile.get("storage") or {}

    def _results(self, client):
        db = self.storage.get("mongodb_results_db", "researcher_results")
        return client[db][self.storage.get("mongodb_results_collection", "experiments")]

    @contextmanager
    def _collection(self):
        with pymongo.MongoClient(get_config().mongo_url) as client:
            yield self._results(client)

    def recent(self, limit):
        with self._collection() as records:
            return list(records.find({"profile": self.name}, {"_id": 0}).sort("inserted_at", -1).limit(limit))

    def get(self, key):
        with self._collection() as records:
            exact = records.find_one({"profile": self.name, "record_id": key}, {"_id": 0})
            if exact:
                return exact
            for field in ("experiment_id", "proposal_name"):
                # Preserve historical direct lookup behavior, but never guess
                # which of several newly scoped trials a legacy alias means.
                doc = records.find_one({"profile": self.name, field: key,
                                        "checkpoint_origin_run_id": {"$exists": False}}, {"_id": 0})
                if doc:
                    return doc
                candidates = list(records.find({"profile": self.name, field: key,
                         "checkpoint_origin_run_id": {"$exists": True}}, {"_id": 0}).limit(2))
                if candidates:
                    return candidates[0] if len(candidates) == 1 else None

    def family(self, family_id):
        with self._collection() as records:
            query = {"profile": self.name, "root_run_family_id": family_id}
            return list(records.find(query, {"_id": 0}).sort("inserted_at", 1))

    def save(self, doc, *, replace):
        with self._collection() as records:
            doc = {**doc, "profile": self.name}
            if not replace:
                return str(records.insert_one(doc).inserted_id)
            key = {"profile": self.name, "experiment_id": doc["experiment_id"],
                   "checkpoint_origin_run_id": {"$exists": False}}
            saved = records.find_one_and_replace(key, doc, upsert=True, projection={"_id": 1},
                                                 return_document=pymongo.ReturnDocument.AFTER)
            return str(saved["_id"])

    def save_scoped(self, doc):
        """Atomically retain canonical evidence and a tracking intent.

        The same logical run/trial may be replayed, but differing evidence may
        never silently overwrite it. Legacy Mongo IDs are never reassigned.
        """
        origin = doc["checkpoint_origin_run_id"]
        key = scoped_result_key(self.name, origin, doc["experiment_id"])
        oid = ObjectId(sha256(key.encode()).hexdigest()[:24])
        # Tracking references, insert time and checkpoint revision are derived
        # or transport fields, independent of the scientific identity.
        digest = _source_hash(doc, self.name)
        mlflow_id = doc.get("mlflow_run_id") or ""
        managed = {**doc, "profile": self.name, "record_id": key, "_id": oid,
                   "source_hash": digest, "tracking_projection": {
                       "version": 1, "status": "completed" if mlflow_id else "pending", "attempts": 0,
                       "target": doc.get("tracking_target", "")}}
        with self._collection() as records:
            try:
                records.update_one({"_id": oid}, {"$setOnInsert": managed}, upsert=True)
            except pymongo.errors.DuplicateKeyError:
                pass
            saved = records.find_one({"_id": oid, "profile": self.name, "record_id": key})
            if not saved or saved.get("source_hash") != digest:
                raise ValueError("Scoped experiment evidence conflicts; use a new trial ID")
            return str(oid), saved

    def claim_tracking(self, oid, *, target=""):
        """Only one publisher may create a tracking run; uncertain attempts are not replayed."""
        token = uuid4().hex
        with self._collection() as records:
            claimed = records.update_one(
                {"_id": ObjectId(oid), "profile": self.name, "tracking_projection.status": "pending",
                 "tracking_projection.target": target},
                {"$set": {"tracking_projection.status": "running", "tracking_projection.token": token},
                 "$inc": {"tracking_projection.attempts": 1}})
            return token if claimed.modified_count else None

    def finish_tracking(self, oid, token, *, run_id="", error=""):
        """Finish only the exact claimed attempt. Failure can mean external effect occurred."""
        status = {"tracking_projection.status": "completed" if run_id else "unknown",
                  "tracking_projection.error": error}
        if run_id:
            status["mlflow_run_id"] = str(run_id)
        with self._collection() as records:
            result = records.update_one(
                {"_id": ObjectId(oid), "profile": self.name, "tracking_projection.status": "running",
                 "tracking_projection.token": token},
                {"$set": status, "$unset": {"tracking_projection.token": ""}})
            if not result.modified_count:
                raise RuntimeError("Tracking projection ownership was lost")

    def scoped_tracking(self, oid):
        with self._collection() as records:
            result = records.find_one({"_id": ObjectId(oid), "profile": self.name},
                                      {"_id": 0, "mlflow_run_id": 1, "tracking_projection": 1})
            if result:
                (result.get("tracking_projection") or {}).pop("token", None)
            return result

    def resolve_tracking(self, oid, *, target, run_id, confirm=False):
        """Attach an externally verified run after quiescing the earlier publisher.

        This is an operator reconciliation, never automatic replay.
        """
        if confirm is not True or not run_id or not target:
            raise ValueError("Confirm quiescence and supply the verified run ID and destination")
        with self._collection() as records:
            result = records.update_one(
                {"_id": ObjectId(oid), "profile": self.name,
                 "tracking_projection.status": {"$in": ["running", "unknown"]},
                 "tracking_projection.target": target},
                {"$set": {"tracking_projection.status": "completed", "mlflow_run_id": str(run_id)},
                 "$unset": {"tracking_projection.error": "", "tracking_projection.token": ""}})
            if not result.modified_count:
                raise ValueError("No matching unresolved tracking projection")

    @classmethod
    def archive(cls, profiles):
        try:
            with pymongo.MongoClient(get_config().mongo_url, serverSelectionTimeoutMS=2500) as client:
                client.admin.command("ping")
                for name, profile in profiles:
                    store = cls({**profile, "name": name})
                    cfg = store.storage
                    db = cfg.get("memory_mongodb_db", cfg.get("mongodb_results_db", "researcher_results"))
                    memory = client[db][cfg.get("memory_mongodb_collection", "memory_records")]
                    for row in memory.find({"domain": name, "_researcher_projection.operation": {"$ne": "delete"}},
                                           {"_researcher_projection": 0, "_researcher_record_revision": 0}):
                        yield name, True, row
                    for row in store._results(client).find({"profile": name}):
                        yield name, False, row
        except pymongo.errors.PyMongoError as exc:
            raise ArchiveUnavailable from exc


class LocalExperimentStore:
    """Run-scoped local evidence with a SQLite claim and legacy JSONL projection.

    The legacy file is append-only. Canonical rows survive a process loss even
    between the external tracking call and the JSONL append.
    """
    def __init__(self, profile, folder):
        self.name = profile["name"]
        self.folder = Path(folder)
        self.path = self.folder / "scoped-results.db"

    def evidence_records(self):
        """Read accepted scoped records and legacy exports without new writes.

        Maintenance must see accepted rows even when legacy export failed.
        Invalid/unreadable evidence propagates to the caller as incomplete.
        """
        if self.path.exists():
            with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                for (doc,) in db.execute("SELECT doc FROM records"):
                    value = json.loads(doc)
                    if value.get("profile") == self.name:
                        yield value
        legacy = self.folder / "results.jsonl"
        if legacy.exists():
            with legacy.open(encoding="utf-8") as stream:
                for line in stream:
                    if line.strip():
                        yield json.loads(line)

    @contextmanager
    def _db(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            with db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("CREATE TABLE IF NOT EXISTS records (id TEXT PRIMARY KEY, doc TEXT NOT NULL)")
                yield db

    def _get(self, db, key):
        row = db.execute("SELECT doc FROM records WHERE id=?", (key,)).fetchone()
        if row is None:
            raise KeyError("Unknown scoped result")
        data = json.loads(row[0])
        if data["profile"] != self.name:
            raise KeyError("Result belongs to a different profile")
        return data

    def _put(self, db, key, data):
        db.execute("UPDATE records SET doc=? WHERE id=?", (json.dumps(data, default=str), key))

    def save_scoped(self, doc):
        key = scoped_result_key(self.name, doc["checkpoint_origin_run_id"], doc["experiment_id"])
        # Local providers already serialize their data into checkpoints. Normalize
        # before hashing so a subsequent load has identical evidence bytes.
        doc = json.loads(json.dumps(doc, default=str))
        digest = _source_hash(doc, self.name)
        saved = {**doc, "profile": self.name, "record_id": key, "source_hash": digest,
                 "tracking_projection": {"version": 1,
                   "status": "completed" if doc.get("mlflow_run_id") else "pending", "attempts": 0,
                   "target": doc.get("tracking_target", "")}}
        with self._db() as db:
            db.execute("INSERT OR IGNORE INTO records VALUES (?,?)", (key, json.dumps(saved)))
            saved = self._get(db, key)
            if saved["source_hash"] != digest:
                raise ValueError("Scoped experiment evidence conflicts; use a new trial ID")
        return key, saved

    def claim_tracking(self, key, *, target=""):
        with self._db() as db:
            data = self._get(db, key)
            tracking = data["tracking_projection"]
            if tracking["status"] != "pending" or tracking["target"] != target:
                return None
            token = uuid4().hex
            tracking.update(status="running", token=token, attempts=tracking["attempts"]+1)
            self._put(db, key, data)
            return token

    def finish_tracking(self, key, token, *, run_id="", error=""):
        with self._db() as db:
            data = self._get(db, key)
            tracking = data["tracking_projection"]
            if tracking.get("token") != token or tracking["status"] != "running":
                raise RuntimeError("Tracking projection ownership was lost")
            tracking.pop("token")
            tracking.update(status="completed" if run_id else "unknown", error=error)
            if run_id:
                data["mlflow_run_id"] = str(run_id)
            self._put(db, key, data)

    def scoped_tracking(self, key):
        with self._db() as db:
            data = self._get(db, key)
            tracking = data["tracking_projection"]
            tracking.pop("token", None)
            return {"tracking_projection": tracking, "mlflow_run_id": data.get("mlflow_run_id", "")}

    def resolve_tracking(self, key, *, target, run_id, confirm=False):
        if confirm is not True or not run_id or not target:
            raise ValueError("Confirm quiescence and supply verified run ID and destination")
        with self._db() as db:
            data = self._get(db, key)
            tracking = data["tracking_projection"]
            if tracking["status"] not in ("running", "unknown") or tracking["target"] != target:
                raise ValueError("No matching unresolved tracking projection")
            tracking.pop("token", None)
            tracking.pop("error", None)
            tracking["status"] = "completed"
            data["mlflow_run_id"] = str(run_id)
            self._put(db, key, data)

    def inspect(self, key):
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            data = self._get(db, key)
            data.get("tracking_projection", {}).pop("token", None)
            return data

    def export_legacy(self, key):
        """Best-effort derived view; confirm a stable terminal projection first.

        A crash after writing a line is detected on the next attempt by its ID.
        Do not overwrite old unscoped lines or repair a damaged file silently.
        """
        with self._db() as db:
            doc = self._get(db, key)
            if doc["tracking_projection"]["status"] in ("pending", "running"):
                return False
            target = self.folder / "results.jsonl"
            if target.exists():
                with FileStore.stream(target, "r", encoding="utf8") as stream:
                    for line in stream:
                        row = json.loads(line)
                        if isinstance(row, dict) and (row.get("result") or {}).get("canonical_record_id") == key:
                            return True
            tracking = dict(doc["tracking_projection"])
            tracking.pop("token", None)
            result = {**doc["raw_result"], "canonical_record_id": key,
                      "canonical_persistence": "completed", "canonical_inserted_at": doc["inserted_at"], "local_result_id": key,
                      "checkpoint_run_id": doc["checkpoint_run_id"],
                      "checkpoint_origin_run_id": doc["checkpoint_origin_run_id"],
                      "tracking_projection": tracking}
            if doc.get("mlflow_run_id"):
                result["mlflow_run_id"] = doc["mlflow_run_id"]
            FileStore.append_result(self.folder, dict(campaign_id=doc.get("campaign_id", ""),
                inserted_at=doc["inserted_at"], direction=doc.get("research_direction", ""), result=result))
            return True


class ArchiveUnavailable(Exception):
    pass


class TrackingStore:
    @staticmethod
    def publish(uri, experiment, proposal_name, experiment_id, direction, metrics, model, profile, *, scope_key=None):
        from mlflow.tracking import MlflowClient
        from mlflow.entities import Metric, Param
        import time

        client = MlflowClient(tracking_uri=uri)
        existing = client.get_experiment_by_name(experiment)
        if existing:
            eid = existing.experiment_id
        else:
            try:
                eid = client.create_experiment(experiment)
            except Exception:
                existing = client.get_experiment_by_name(experiment)
                if not existing:
                    raise
                eid = existing.experiment_id
        run = client.create_run(eid, run_name=f"{proposal_name}_{experiment_id[:8]}",
                                tags={"experiment_id": experiment_id, "profile": profile, "source": "researcher_pipeline",
                                      **({"researcher_record_id": scope_key} if scope_key else {})})
        key = run.info.run_id
        try:
            values = {**metrics, **{f"model_{k}": v for k, v in ((model or {}).get("metrics") or {}).items()}}
            now = int(time.time() * 1000)
            client.log_batch(key, params=[Param("proposal_name", proposal_name), Param("research_direction", direction[:250])],
                             metrics=[Metric(k, float(v), now, 0) for k, v in values.items() if type(v) in (int, float)])
        except Exception:
            client.set_terminated(key, status="FAILED")
            raise
        client.set_terminated(key)
        return key

    @staticmethod
    def bundle(profile: dict[str, Any], metadata: dict[str, Any]) -> dict[str, Any]:
        cfg = get_config()
        run_id = str(metadata.get("mlflow_run_id") or "")
        tracking_uri = str(metadata.get("mlflow_tracking_uri") or getattr(cfg, "mlflow_uri", "") or "")
        experiment_name = str(metadata.get("mlflow_experiment") or (profile.get("storage") or {}).get("mlflow_experiment", ""))
        if not run_id or not tracking_uri:
            return {
                "tracking_uri": tracking_uri,
                "experiment_name": experiment_name,
                "run_id": run_id,
                "run": None,
                "ui_url": "",
            }

        try:
            from mlflow.tracking import MlflowClient
            client = MlflowClient(tracking_uri=tracking_uri)
            run = client.get_run(run_id)
            experiment_id = str(run.info.experiment_id)
            return {
                "tracking_uri": tracking_uri,
                "experiment_name": experiment_name,
                "run_id": run_id,
                "run": {
                    "info": {
                        "run_id": run.info.run_id,
                        "experiment_id": experiment_id,
                        "status": run.info.status,
                        "start_time": run.info.start_time,
                        "end_time": run.info.end_time,
                    },
                    "data": {
                        "metrics": dict(run.data.metrics),
                        "params": dict(run.data.params),
                        "tags": dict(run.data.tags),
                    },
                },
                "ui_url": f"{tracking_uri.rstrip('/')}/#/experiments/{experiment_id}/runs/{run_id}",
            }
        except Exception as exc:
            return {
                "tracking_uri": tracking_uri,
                "experiment_name": experiment_name,
                "run_id": run_id,
                "run": None,
                "ui_url": "",
                "error": str(exc),
            }
