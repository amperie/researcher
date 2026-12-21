"""Profile-scoped experiment persistence and tracking."""
from contextlib import contextmanager
from typing import Any

import pymongo

from configs.config import get_config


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
            for field in ("experiment_id", "proposal_name"):
                doc = records.find_one({"profile": self.name, field: key}, {"_id": 0})
                if doc:
                    return doc

    def family(self, family_id):
        with self._collection() as records:
            query = {"profile": self.name, "root_run_family_id": family_id}
            return list(records.find(query, {"_id": 0}).sort("inserted_at", 1))

    def save(self, doc, *, replace):
        with self._collection() as records:
            doc = {**doc, "profile": self.name}
            if not replace:
                return str(records.insert_one(doc).inserted_id)
            key = {"profile": self.name, "experiment_id": doc["experiment_id"]}
            saved = records.find_one_and_replace(key, doc, upsert=True, projection={"_id": 1},
                                                 return_document=pymongo.ReturnDocument.AFTER)
            return str(saved["_id"])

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
                    for row in memory.find({"domain": name}):
                        yield name, True, row
                    for row in store._results(client).find({"profile": name}):
                        yield name, False, row
        except pymongo.errors.PyMongoError as exc:
            raise ArchiveUnavailable from exc


class ArchiveUnavailable(Exception):
    pass


class TrackingStore:
    @staticmethod
    def publish(uri, experiment, proposal_name, experiment_id, direction, metrics, model, profile):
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
                                tags={"experiment_id": experiment_id, "profile": profile, "source": "researcher_pipeline"})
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
