"""Scan and delete backend artifacts that are orphaned from canonical Mongo memory records."""
from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
from typing import Any, Callable

from researcher.storage import FileStore

from configs.config import dev_path
from core.artifacts.spool import ArtifactSpool
from core.artifacts.store import ArtifactBackend, ArtifactMetadataStore, get_artifact_store
from core.memory.backends import (
    MemoryDocumentStore,
    MemoryGraphStore,
    NoopMemoryGraphStore,
    MemoryVectorStore,
    get_memory_document_store,
    get_memory_graph_store,
    get_memory_vector_store,
)
from core.utils.logger import get_logger

log = get_logger(__name__)


@dataclass
class OrphanCleanupService:
    """Maintains derived storage by treating Mongo memory records as the master set."""

    profile_name: str
    profile: dict[str, Any]
    document_store: MemoryDocumentStore | None = None
    vector_store: MemoryVectorStore | None = None
    graph_store: MemoryGraphStore | None = None
    artifact_metadata_store: ArtifactMetadataStore | None = None
    artifact_backend: ArtifactBackend | None = None
    backend_errors: list[dict[str, str]] = field(default_factory=list)
    artifact_spool: ArtifactSpool | None = None
    canonical_artifact_ids: Callable[[], set[str]] | None = None

    def __post_init__(self) -> None:
        if self.document_store is None:
            self.document_store = get_memory_document_store(self.profile)
        if self.vector_store is None:
            self.vector_store = get_memory_vector_store(self.profile)
        if self.graph_store is None:
            try:
                self.graph_store = get_memory_graph_store(self.profile)
            except Exception as exc:
                self.backend_errors.append({
                    "backend": "neo4j",
                    "id": self.profile_name,
                    "error": str(exc),
                })
                log.warning(
                    "maintenance.orphans | Falling back to noop graph store for profile=%r: %s",
                    self.profile_name,
                    exc,
                )
                self.graph_store = NoopMemoryGraphStore()
        if self.artifact_metadata_store is None or self.artifact_backend is None:
            artifact_store = get_artifact_store(self.profile)
            self.artifact_metadata_store = artifact_store.metadata_store
            self.artifact_backend = artifact_store.backend
            self.artifact_spool = self.artifact_spool or artifact_store.spool
        if self.artifact_spool is None:
            # A profile can retain pending evidence from a prior durable
            # configuration; never assume opt-out means old spool is empty.
            self.artifact_spool = ArtifactSpool(dev_path("artifact_spool", self.profile_name))

    def scan(self) -> dict[str, Any]:
        errors = list(self.backend_errors)
        def read(name, fn, fallback):
            try:
                return fn()
            except Exception as exc:
                errors.append({"backend": name, "id": self.profile_name, "error": str(exc)})
                return fallback
        memory_record_ids, referenced_artifact_ids = read("memory", lambda: _memory_master_sets(self.document_store), (set(), set()))
        scan_artifact_ids = self.canonical_artifact_ids or (
            lambda: _canonical_artifact_ids(self.profile_name, self.profile))
        referenced_artifact_ids.update(read("canonical_results", scan_artifact_ids, set()))
        chroma_ids = read("chroma", lambda: _list_vector_ids(self.vector_store, domain=self.profile_name), set())
        neo4j_ids = read("neo4j", lambda: _list_graph_record_ids(self.graph_store, domain=self.profile_name), set())
        artifact_docs = read("artifact_metadata", lambda: self.artifact_metadata_store.find({}, limit=0), [])
        # Metadata may itself contain references to dependent artifacts
        # (e.g. validation result -> test file). Preserve them conservatively.
        for doc in artifact_docs:
            referenced_artifact_ids.update(_artifact_ids(doc.get("metadata") or {}))
        pending = read("artifact_spool", self.artifact_spool.pending, [])
        if any(item["status"] in {"unreadable", "incomplete_staging"} for item in pending):
            errors.append({"backend": "artifact_spool", "id": self.profile_name, "error": "Incomplete artifact spool scan; deletion not safe"})
        pending_ids = {item["artifact_id"] for item in pending}
        pending_keys = {item.get("storage_key") for item in pending}
        protected_keys = {doc.get("storage_key") for doc in artifact_docs
                          if doc.get("profile_name") != self.profile_name or doc.get("artifact_id") in referenced_artifact_ids}
        protected_keys.update(pending_keys)
        storage_keys = read("artifact_storage", lambda: _list_artifact_storage_keys(self.artifact_backend), set())

        artifact_docs_by_id = {
            str(doc.get("artifact_id") or ""): doc
            for doc in artifact_docs
            if doc.get("profile_name") == self.profile_name and doc.get("artifact_id")
        }
        artifact_keys_by_id = {
            artifact_id: str(doc.get("storage_key") or "")
            for artifact_id, doc in artifact_docs_by_id.items()
            if str(doc.get("storage_key") or "")
        }

        orphan_chroma_ids = sorted(chroma_ids - memory_record_ids)
        orphan_neo4j_ids = sorted(neo4j_ids - memory_record_ids)
        pending_ids.update(artifact_id for artifact_id, doc in artifact_docs_by_id.items()
                           if doc.get("upload_status") == "pending" or doc.get("storage_backend") == "local_spool")
        protected_keys.update(artifact_keys_by_id.get(artifact_id) for artifact_id in pending_ids)
        orphan_artifact_ids = sorted(set(artifact_docs_by_id) - referenced_artifact_ids - pending_ids)
        orphan_artifact_docs = [artifact_docs_by_id[artifact_id] for artifact_id in orphan_artifact_ids]
        orphan_storage_keys = sorted(
            {
                key
                for artifact_id, key in artifact_keys_by_id.items()
                if artifact_id in orphan_artifact_ids and key and key not in protected_keys
            }
        )
        from core.artifacts.store import _slug
        tracked_keys = {doc.get("storage_key") for doc in artifact_docs} | pending_keys
        prefix = "/".join(filter(None, [getattr(self.artifact_backend, "prefix", "").strip("/"), _slug(self.profile_name)])) + "/"
        untracked_storage_keys = sorted(
            {
                key
                for key in storage_keys
                if key not in tracked_keys and key.startswith(prefix)
            }
        )

        if errors:
            # A partial source-of-truth scan must not label known-live data
            # as orphaned simply because the authoritative backend is down.
            orphan_chroma_ids, orphan_neo4j_ids, orphan_artifact_docs, orphan_storage_keys, untracked_storage_keys = [], [], [], [], []
        return {
            "profile_name": self.profile_name,
            "complete": not errors,
            "pending_artifacts": pending,
            "counts": {
                "memory_records": len(memory_record_ids),
                "referenced_artifacts": len(referenced_artifact_ids),
                "chroma_records": len(chroma_ids),
                "neo4j_records": len(neo4j_ids),
                "artifact_metadata_records": len(artifact_docs_by_id),
                "artifact_storage_objects": len(storage_keys),
                "orphan_chroma_records": len(orphan_chroma_ids),
                "orphan_neo4j_records": len(orphan_neo4j_ids),
                "orphan_artifact_metadata_records": len(orphan_artifact_docs),
                "orphan_artifact_storage_objects": len(orphan_storage_keys),
                "untracked_artifact_storage_objects": len(untracked_storage_keys),
            },
            "orphans": {
                "chroma_record_ids": orphan_chroma_ids,
                "neo4j_record_ids": orphan_neo4j_ids,
                "artifact_metadata_records": orphan_artifact_docs,
                "artifact_storage_keys": orphan_storage_keys,
            },
            "untracked": {
                "artifact_storage_keys": untracked_storage_keys,
            },
            "errors": errors,
        }

    def delete(self) -> dict[str, Any]:
        """Explicit maintenance operation; stop writers before scanning/deleting."""
        scan = self.scan()
        deleted = {
            "chroma_records": 0,
            "neo4j_records": 0,
            "artifact_metadata_records": 0,
            "artifact_storage_objects": 0,
        }
        errors: list[dict[str, str]] = []
        errors.extend(scan["errors"])
        if not scan.get("complete", False):
            return {**scan, "deleted": deleted, "errors": errors}

        for record_id in scan["orphans"]["chroma_record_ids"]:
            try:
                self.vector_store.delete(record_id)
                deleted["chroma_records"] += 1
            except Exception as exc:
                errors.append({"backend": "chroma", "id": str(record_id), "error": str(exc)})

        for record_id in scan["orphans"]["neo4j_record_ids"]:
            try:
                self.graph_store.delete_record(record_id)
                deleted["neo4j_records"] += 1
            except Exception as exc:
                errors.append({"backend": "neo4j", "id": str(record_id), "error": str(exc)})

        try:
            self.graph_store.prune_orphan_entities()
        except Exception as exc:
            errors.append({"backend": "neo4j", "id": "prune_orphan_entities", "error": str(exc)})

        failed_keys = set()
        for artifact in scan["orphans"]["artifact_metadata_records"]:
            artifact_id = str(artifact.get("artifact_id") or "")
            if not artifact_id:
                continue
            try:
                self.artifact_spool.begin_delete(artifact_id)
                self.artifact_metadata_store.delete(artifact_id)
                deleted["artifact_metadata_records"] += 1
            except Exception as exc:
                errors.append({"backend": "artifact_metadata", "id": artifact_id, "error": str(exc)})
                failed_keys.add(artifact.get("storage_key"))

        for key in scan["orphans"]["artifact_storage_keys"]:
            if key in failed_keys:
                continue
            try:
                self.artifact_backend.delete(str(key))
                deleted["artifact_storage_objects"] += 1
            except Exception as exc:
                errors.append({"backend": "artifact_storage", "id": str(key), "error": str(exc)})

        return {
            **scan,
            "deleted": deleted,
            "errors": errors,
        }


def scan_profiles(profiles: dict[str, dict[str, Any]]) -> dict[str, Any]:
    results = [OrphanCleanupService(profile_name=name, profile=profile).scan() for name, profile in profiles.items()]
    return _aggregate_results(results, mode="scan")


def delete_profile_orphans(profiles: dict[str, dict[str, Any]]) -> dict[str, Any]:
    results = [OrphanCleanupService(profile_name=name, profile=profile).delete() for name, profile in profiles.items()]
    return _aggregate_results(results, mode="delete")


def _aggregate_results(results: list[dict[str, Any]], *, mode: str) -> dict[str, Any]:
    totals = {
        "memory_records": 0,
        "referenced_artifacts": 0,
        "chroma_records": 0,
        "neo4j_records": 0,
        "artifact_metadata_records": 0,
        "artifact_storage_objects": 0,
        "orphan_chroma_records": 0,
        "orphan_neo4j_records": 0,
        "orphan_artifact_metadata_records": 0,
        "orphan_artifact_storage_objects": 0,
        "untracked_artifact_storage_objects": 0,
    }
    deleted = {
        "chroma_records": 0,
        "neo4j_records": 0,
        "artifact_metadata_records": 0,
        "artifact_storage_objects": 0,
    }
    errors: list[dict[str, str]] = []

    for result in results:
        for key in totals:
            totals[key] += int((result.get("counts") or {}).get(key, 0))
        for key in deleted:
            deleted[key] += int((result.get("deleted") or {}).get(key, 0))
        errors.extend(result.get("errors") or [])

    payload = {
        "mode": mode,
        "profiles": results,
        "totals": totals,
        "errors": errors,
    }
    if mode == "delete":
        payload["deleted"] = deleted
    return payload


def _memory_master_sets(document_store: MemoryDocumentStore) -> tuple[set[str], set[str]]:
    record_ids: set[str] = set()
    artifact_ids: set[str] = set()
    for doc in document_store.find({}, limit=0):
        record_id = str(doc.get("record_id") or "")
        if record_id:
            record_ids.add(record_id)
        artifact_ids.update(_artifact_ids(doc))
    return record_ids, artifact_ids


def _artifact_ids(document):
    """Recognize framework artifact references anywhere in canonical evidence."""
    refs = set()
    stack = [document]
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            for key, item in value.items():
                if key == "artifact_id" or str(key).endswith("_artifact_id"):
                    if isinstance(item, str) and item:
                        refs.add(item)
                elif key == "artifact_ids" or str(key).endswith("_artifact_ids"):
                    if isinstance(item, (list, tuple)):
                        refs.update(i for i in item if isinstance(i, str) and i)
                if isinstance(item, (dict, list, tuple)):
                    stack.append(item)
        elif isinstance(value, (list, tuple)):
            stack.extend(value)
    return refs


def _canonical_artifact_ids(profile_name, profile):
    """Scan profile-owned result evidence and standard checkpoints, read-only.

    Local scoped SQLite rows may be accepted even when legacy JSONL export
    failed. Mongo results can likewise precede the memory projection.
    Any malformed/unreadable evidence fails the entire maintenance scan closed.
    """
    from core.results import ExperimentStore, LocalExperimentStore

    refs = set()
    local = (profile.get("storage") or {}).get("local_results_dir")
    if local:
        for doc in LocalExperimentStore({**profile, "name": profile_name}, local).evidence_records():
            refs.update(_artifact_ids(doc))
    else:
        for doc in ExperimentStore({**profile, "name": profile_name}).recent(0):
            refs.update(_artifact_ids(doc))

    # Standard checkpoint snapshots carry in-progress artifact references
    # before a scientific result can be accepted or memory projected.
    folder = dev_path("state", profile_name)
    if folder.exists():
        for path in folder.rglob("*.json"):
            refs.update(_artifact_ids(FileStore.load(path)))
    return refs


def _list_vector_ids(vector_store: MemoryVectorStore, *, domain: str | None = None) -> set[str]:
    list_ids = getattr(vector_store, "list_ids", None)
    if callable(list_ids):
        values = list_ids(domain=domain)
        return {str(item) for item in values if item}
    raise RuntimeError("Vector backend has no scoped listing capability")


def _list_graph_record_ids(graph_store: MemoryGraphStore, *, domain: str | None = None) -> set[str]:
    list_record_ids = getattr(graph_store, "list_record_ids", None)
    if callable(list_record_ids):
        values = list_record_ids(domain=domain)
        return {str(item) for item in values if item}
    raise RuntimeError("Graph backend has no scoped listing capability")


def _list_artifact_storage_keys(artifact_backend: ArtifactBackend) -> set[str]:
    list_keys = getattr(artifact_backend, "list_keys", None)
    if callable(list_keys):
        return {str(item) for item in list_keys() if item}
    raise RuntimeError("Artifact backend has no key listing capability")
