"""Read-only discovery of saved experiments in configured Researcher databases."""
import base64
import os
from hashlib import sha256

import pymongo
from bson import ObjectId

from configs.config import get_config


def _collections(client):
    names = os.getenv("RESEARCHER_HISTORY_DATABASES", "researcher,researcher_results")
    for db in dict.fromkeys(n.strip() for n in names.split(",") if n.strip()):
        for name in sorted(client[db].list_collection_names()):
            if name == "experiments" or name.endswith("_experiments"):
                owner, date = "profile", "inserted_at"
            elif name in {"memory", "memory_records"} or name.endswith(("_memory", "_memory_records")):
                owner, date = "domain", "created_at"
            else:
                continue
            namespace = sha256(f"{db}\0{name}".encode()).hexdigest()[:24]
            yield namespace, client[db][name], owner, date


def _query(owner, profile):
    query = {owner: profile if profile else {"$type": "string", "$ne": ""}}
    if owner == "domain":
        query.update(object_type={"$in": ["pipeline_run", "experiment_result"]},
                     **{"_researcher_projection.operation": {"$ne": "delete"}})
    else:
        query["$or"] = [{field: {"$type": "string", "$ne": ""}}
                        for field in ("experiment_id", "record_id", "proposal_name")]
    return query


def _key(namespace, identifier):
    if isinstance(identifier, ObjectId):
        return f"mongo-{namespace}-o{identifier}"
    if isinstance(identifier, str):
        value = base64.urlsafe_b64encode(identifier.encode()).decode().rstrip("=")
        return f"mongo-{namespace}-s{value}"


def rows(profile, limit):
    fields = dict(profile=1, domain=1, inserted_at=1, created_at=1, title=1,
                  proposal_name=1, experiment_id=1, record_id=1, root_run_family_id=1)
    fields["metadata.root_run_family_id"] = 1
    with pymongo.MongoClient(get_config().mongo_url, serverSelectionTimeoutMS=2500) as client:
        for namespace, collection, owner, date in _collections(client):
            for doc in collection.find(_query(owner, profile), fields).sort([(date, -1), ("_id", -1)]).limit(limit):
                key = _key(namespace, doc["_id"])
                if key:
                    yield dict(profile_name=doc[owner], record_id=key, read_only=True,
                               stored_id=doc.get("record_id") or doc.get("experiment_id"),
                               title=doc.get("title") or doc.get("proposal_name") or doc.get("experiment_id") or doc.get("record_id"),
                               root_run_family_id=doc.get("root_run_family_id") or (doc.get("metadata") or {}).get("root_run_family_id"),
                               created_at=str(doc.get(date) or ""), source="historical_mongo")


def get(profile, key, *, include_evidence=False):
    _, namespace, token = key.split("-", 2)
    try:
        if token.startswith("o") and ObjectId.is_valid(token[1:]):
            identifier = ObjectId(token[1:])
        elif token.startswith("s"):
            identifier = base64.urlsafe_b64decode(token[1:] + "===").decode()
        else:
            raise ValueError
    except ValueError:
        raise KeyError(key) from None
    if _key(namespace, identifier) != key:
        raise KeyError(key)
    with pymongo.MongoClient(get_config().mongo_url, serverSelectionTimeoutMS=2500) as client:
        for scope, collection, owner, _ in _collections(client):
            if scope == namespace:
                doc = collection.find_one({**_query(owner, profile), "_id": identifier}, {"_id": 0})
                if doc:
                    if not include_evidence:
                        return doc, owner == "domain"
                    related = []
                    metadata = doc.get("metadata") or {}
                    family = metadata.get("root_run_family_id")
                    content = doc.get("content")
                    planning_ids = content.get("planning_evidence_ids") if isinstance(content, dict) else None
                    anchor = owner == "domain" and doc.get("object_type") == "pipeline_run"
                    if anchor and isinstance(planning_ids, list):
                        ids = [rid for rid in planning_ids[:250] if isinstance(rid, str)]
                        query = {"domain": profile, "record_id": {"$in": ids},
                                 "object_type": {"$in": ["research_summary", "idea", "refined_idea", "proposal", "implementation_plan"]},
                                 "_researcher_projection.operation": {"$ne": "delete"}}
                        by_id = {item["record_id"]: item for item in collection.find(query, {"_id": 0, "_researcher_projection": 0})}
                        related = [by_id[rid] for rid in ids if rid in by_id]
                    elif anchor and isinstance(family, str) and family:
                        query = {"domain": profile, "metadata.root_run_family_id": family,
                                 "_researcher_projection.operation": {"$ne": "delete"}}
                        anchors = collection.count_documents({**query, "object_type": "pipeline_run"}, limit=2)
                        if anchors == 1:
                            query["object_type"] = {"$in": ["research_summary", "idea", "refined_idea",
                                "proposal", "implementation_plan", "implementation", "next_step"]}
                            related = list(collection.find(query, {"_id": 0, "_researcher_projection": 0})
                                           .sort([("created_at", 1), ("_id", 1)]).limit(250))
                    return doc, owner == "domain", related
                break
    raise KeyError(key)
