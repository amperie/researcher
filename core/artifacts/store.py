"""Artifact storage with Mongo metadata plus pluggable file backends."""
from __future__ import annotations

import hashlib
import json
import mimetypes
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4
from researcher.events import span

import pymongo

from configs.config import get_config, dev_path
from core.artifacts.spool import ArtifactSpool, atomic_copy, atomic_bytes
from core.utils.logger import get_logger

log = get_logger(__name__)


class ArtifactBackend(Protocol):
    """Backend that stores artifact bytes and returns a storage URI."""

    backend_name: str

    def put_file(self, src_path: str | Path, key: str) -> str: ...

    def put_bytes(self, data: bytes, key: str, content_type: str | None = None) -> str: ...

    def list_keys(self) -> list[str]: ...

    def delete(self, key: str) -> None: ...


class ArtifactMetadataStore(Protocol):
    """Metadata registry for stored artifacts."""

    def put(self, record: dict[str, Any]) -> dict[str, Any]: ...

    def get(self, artifact_id: str) -> dict[str, Any] | None: ...

    def find(self, filters: dict[str, Any], limit: int = 50) -> list[dict[str, Any]]: ...

    def delete(self, artifact_id: str) -> None: ...


@dataclass
class FilesystemArtifactBackend:
    """Store artifacts on the local filesystem under a managed root."""

    root: Path
    backend_name: str = "filesystem"

    def put_file(self, src_path: str | Path, key: str) -> str:
        src = Path(src_path)
        dest = self._path(key)
        atomic_copy(src, dest)
        log.debug("artifacts.store | Filesystem stored file src=%r dest=%r", str(src), str(dest))
        return str(dest.resolve())

    def put_bytes(self, data: bytes, key: str, content_type: str | None = None) -> str:
        dest = self._path(key)
        atomic_bytes(dest, data)
        log.debug(
            "artifacts.store | Filesystem stored bytes dest=%r size_bytes=%d content_type=%r",
            str(dest),
            len(data),
            content_type,
        )
        return str(dest.resolve())

    def _path(self, key):
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root.resolve()) or path == self.root.resolve():
            raise ValueError("Artifact key escapes filesystem backend root")
        return path

    def fingerprint(self, key):
        path = self._path(key)
        return {"sha256": _sha256_file(path), "size_bytes": path.stat().st_size}

    def list_keys(self) -> list[str]:
        if not self.root.exists():
            return []
        return [str(path.relative_to(self.root)).replace("\\", "/") for path in self.root.rglob("*") if path.is_file()]

    def delete(self, key: str) -> None:
        dest = self._path(key)
        if not dest.exists():
            return
        dest.unlink()
        parent = dest.parent
        while parent != self.root.resolve() and parent.exists():
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent


@dataclass
class S3ArtifactBackend:
    """Store artifacts in S3-compatible object storage such as MinIO."""

    bucket: str
    prefix: str = ""
    endpoint_url: str | None = None
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    region_name: str | None = None
    secure: bool = True
    client: Any | None = None
    backend_name: str = "s3"

    def __post_init__(self) -> None:
        if self.client is None:
            import boto3
            from botocore.config import Config

            self.client = boto3.client(
                "s3",
                endpoint_url=self.endpoint_url,
                aws_access_key_id=self.aws_access_key_id,
                aws_secret_access_key=self.aws_secret_access_key,
                region_name=self.region_name,
                config=Config(connect_timeout=5, read_timeout=30, retries={"max_attempts": 1, "mode": "standard"}),
            )

    def put_file(self, src_path: str | Path, key: str) -> str:
        return self.put_file_with_type(src_path, key, mimetypes.guess_type(str(src_path))[0])

    def put_file_with_type(self, src_path: str | Path, key: str, content_type: str | None = None) -> str:
        object_key = self._object_key(key)
        extra_args = {"ContentType": content_type} if content_type else {}
        with Path(src_path).open("rb") as fh:
            self.client.upload_fileobj(fh, self.bucket, object_key, ExtraArgs=extra_args or None)
        log.debug(
            "artifacts.store | S3 stored file src=%r bucket=%r key=%r",
            str(src_path),
            self.bucket,
            object_key,
        )
        return self._uri(object_key)

    def put_bytes(self, data: bytes, key: str, content_type: str | None = None) -> str:
        object_key = self._object_key(key)
        kwargs: dict[str, Any] = {
            "Bucket": self.bucket,
            "Key": object_key,
            "Body": data,
        }
        if content_type:
            kwargs["ContentType"] = content_type
        self.client.put_object(**kwargs)
        log.debug(
            "artifacts.store | S3 stored bytes bucket=%r key=%r size_bytes=%d content_type=%r",
            self.bucket,
            object_key,
            len(data),
            content_type,
        )
        return self._uri(object_key)

    def fingerprint(self, key):
        # key is the persisted object key (already prefixed). ETag is NOT
        # an authoritative SHA-256, especially for multipart uploads.
        response = self.client.get_object(Bucket=self.bucket, Key=key)
        body = response["Body"]
        digest = hashlib.sha256()
        size = 0
        try:
            for chunk in iter(lambda: body.read(1024 * 1024), b""):
                digest.update(chunk)
                size += len(chunk)
        finally:
            body.close()
        return {"sha256": digest.hexdigest(), "size_bytes": size}

    def list_keys(self) -> list[str]:
        continuation_token: str | None = None
        seen_tokens: set[str] = set()
        keys: list[str] = []
        while True:
            kwargs: dict[str, Any] = {"Bucket": self.bucket}
            if continuation_token:
                kwargs["ContinuationToken"] = continuation_token
            response = self.client.list_objects_v2(**kwargs)
            if not isinstance(response, dict) or type(response.get("IsTruncated")) is not bool:
                raise RuntimeError("Incomplete S3 listing: invalid pagination response")
            contents = response.get("Contents", [])
            if not isinstance(contents, list):
                raise RuntimeError("Incomplete S3 listing: invalid Contents")
            for item in contents:
                key = item.get("Key") if isinstance(item, dict) else None
                if not isinstance(key, str) or not key:
                    raise RuntimeError("Incomplete S3 listing: invalid object Key")
                keys.append(key)
            if not response["IsTruncated"]:
                break
            continuation_token = response.get("NextContinuationToken")
            if not isinstance(continuation_token, str) or not continuation_token.strip():
                # A truncated page without a usable token is not a complete
                # inventory, and must not authorize orphan deletion.
                raise RuntimeError("Incomplete S3 listing: missing or invalid continuation token")
            if continuation_token in seen_tokens:
                raise RuntimeError("Incomplete S3 listing: repeated continuation token")
            seen_tokens.add(continuation_token)
        return keys

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)
        log.debug("artifacts.store | S3 deleted object bucket=%r key=%r", self.bucket, key)

    def _object_key(self, key: str) -> str:
        cleaned = key.lstrip("/").replace("\\", "/")
        if self.prefix:
            return f"{self.prefix.rstrip('/')}/{cleaned}"
        return cleaned

    def _uri(self, object_key: str) -> str:
        if self.endpoint_url:
            return f"{self.endpoint_url.rstrip('/')}/{self.bucket}/{object_key}"
        scheme = "https" if self.secure else "http"
        return f"{scheme}://{self.bucket}.s3.amazonaws.com/{object_key}"


@dataclass
class MongoArtifactMetadataStore:
    """Mongo-backed registry for artifact metadata and references."""

    mongo_url: str
    db_name: str
    collection_name: str = "artifacts"
    client: Any | None = None

    def __post_init__(self) -> None:
        if self.client is None:
            self.client = pymongo.MongoClient(self.mongo_url)

    def close(self):
        self.client.close()

    @property
    def collection(self) -> Any:
        return self.client[self.db_name][self.collection_name]

    def put(self, record: dict[str, Any]) -> dict[str, Any]:
        doc = dict(record)
        self.collection.replace_one({"artifact_id": doc["artifact_id"]}, doc, upsert=True)
        log.info(
            "artifacts.store | Metadata upserted artifact_id=%r type=%r backend=%r uri=%r",
            doc.get("artifact_id"),
            doc.get("artifact_type"),
            doc.get("storage_backend"),
            doc.get("uri"),
        )
        return doc

    def put_pending(self, record: dict[str, Any]) -> None:
        """Publish pending evidence only if the ID has no canonical record.

        Never replace a concurrent uploaded record, even if its earlier
        metadata commit response was lost.
        """
        self.collection.update_one({"artifact_id": record["artifact_id"]}, {"$setOnInsert": dict(record)}, upsert=True)

    def get(self, artifact_id: str) -> dict[str, Any] | None:
        record = self.collection.find_one({"artifact_id": artifact_id})
        if not record:
            return None
        record.pop("_id", None)
        return record

    def find(self, filters: dict[str, Any], limit: int = 50) -> list[dict[str, Any]]:
        docs = list(self.collection.find(filters).limit(limit))
        for doc in docs:
            doc.pop("_id", None)
        return docs

    def delete(self, artifact_id: str) -> None:
        self.collection.delete_one({"artifact_id": artifact_id})
        log.info("artifacts.store | Metadata deleted artifact_id=%r", artifact_id)


@dataclass
class ArtifactStore:
    """Coordinates byte storage and Mongo metadata registration."""

    metadata_store: ArtifactMetadataStore
    backend: ArtifactBackend
    spool: ArtifactSpool | None = None

    def _destination(self):
        return _destination_identity(self.backend, self.metadata_store)

    def _persist(self, key, record, *, src=None, data=None):
        with span("artifact.publish", call_id=uuid4().hex) as operation:
            saved = self._persist_bytes(key, record, src=src, data=data)
            pending = isinstance(saved, dict) and saved.get("upload_status") == "pending"
            operation.complete("pending" if pending else "completed", pending_projections=int(pending))
            return saved

    def _persist_bytes(self, key, record, *, src=None, data=None):
        if self.spool is None:
            # Preserve direct-storage behavior, but ensure the hash describes
            # the exact bytes uploaded even if a source changes during copying.
            if src is not None:
                with tempfile.TemporaryDirectory(prefix="artifact-snapshot-") as temp:
                    snapshot = Path(temp) / Path(src).name
                    atomic_copy(Path(src), snapshot)
                    if _sha256_file(snapshot) != record["sha256"] or snapshot.stat().st_size != record["size_bytes"]:
                        raise ValueError("Artifact changed during staging")
                    uri = self.backend.put_file(snapshot, key)
            else:
                uri = self.backend.put_bytes(data, key, content_type="application/json")
            return self.metadata_store.put({**record, "uri": uri, **_artifact_location(self.backend, key, uri)})
        target = self._destination()
        folder = self.spool.stage(key, record, src=src, data=data, target=target)
        delivered = self.spool.deliver(folder, self.backend, self.metadata_store, _artifact_location,
                                       target=target, return_pending=True)
        if delivered.get("upload_status") == "pending":
            log.warning("Artifact %s queued for retry: %s", record["artifact_id"], delivered.get("projection_error", "pending"))
        return delivered

    def flush_pending(self, *, dry_run=False, respect_backoff=False):
        with span("artifact.inspect_pending" if dry_run else "artifact.flush", call_id=uuid4().hex) as operation:
            results = self.spool.flush(self.backend, self.metadata_store, _artifact_location, target=self._destination(),
                                      dry_run=dry_run, respect_backoff=respect_backoff) if self.spool else []
            if dry_run:
                operation.complete("completed", pending_projections=len(results))
            elif results:
                operation.complete("partial", failed_projections=len(results))
            return results

    def pending_projections(self):
        return self.spool.pending() if self.spool else []

    def resolve(self, reference):
        """Canonical metadata wins over a cached URI; no historical ref rewrite."""
        artifact_id = reference if isinstance(reference, str) else reference.get("artifact_id")
        if not artifact_id:
            return dict(reference) if isinstance(reference, dict) else None
        unavailable = False
        try:
            record = self.metadata_store.get(artifact_id)
        except Exception:
            record = None
            unavailable = True
        return _resolve_record(artifact_id, record, self.spool, unavailable=unavailable,
                               fallback=reference if isinstance(reference, dict) else {})

    def verify(self, reference):
        """Explicit byte verification; do not manufacture legacy expected hashes."""
        record = self.resolve(reference)
        if not record:
            return {"status": "missing", "reason": "Artifact record not found"}
        result = {"artifact_id": record.get("artifact_id"), "expected_sha256": record.get("sha256"),
                  "expected_size_bytes": record.get("size_bytes")}
        if record.get("integrity_status") in {"missing", "corrupt"}:
            return {**result, "status": record["integrity_status"], "reason": record.get("error")}
        if not record.get("uri"):
            return {**result, "status": "unverified", "reason": record.get("error") or "No resolved URI"}
        try:
            if record.get("storage_backend") == "local_spool":
                if not self.spool:
                    return {**result, "status": "unverified", "reason": "Local spool not configured"}
                path = self.spool.root / self.spool._id(record["artifact_id"]) / "payload"
                observed = {"sha256": _sha256_file(path), "size_bytes": path.stat().st_size}
                verified_status = "pending"  # Local evidence, not remote upload.
            else:
                if record.get("storage_backend") != self.backend.backend_name:
                    return {**result, "status": "unverified", "reason": "Artifact backend differs from configured backend"}
                if isinstance(self.backend, S3ArtifactBackend) and (
                    record.get("storage_bucket") not in (None, "", self.backend.bucket)
                    or record.get("storage_endpoint_url") not in (None, "", self.backend.endpoint_url)
                ):
                    return {**result, "status": "unverified", "reason": "Recorded artifact destination differs"}
                key = record.get("storage_key")
                if not key:
                    return {**result, "status": "unverified", "reason": "Artifact has no recorded storage key"}
                if isinstance(self.backend, FilesystemArtifactBackend) and Path(record["uri"]).resolve() != self.backend._path(key):
                    return {**result, "status": "unverified", "reason": "Recorded artifact URI differs from configured filesystem path"}
                if isinstance(self.backend, S3ArtifactBackend):
                    prefix = self.backend.prefix.strip("/")
                    if prefix and not key.startswith(prefix + "/"):
                        return {**result, "status": "unverified", "reason": "Recorded key differs from configured S3 prefix"}
                    if record["uri"] != self.backend._uri(key):
                        return {**result, "status": "unverified", "reason": "Recorded URI differs from configured S3 destination"}
                fingerprint = getattr(self.backend, "fingerprint", None)
                if not callable(fingerprint):
                    return {**result, "status": "unverified", "reason": "Backend has no integrity capability"}
                observed = fingerprint(key)
                verified_status = "verified"
        except FileNotFoundError:
            return {**result, "status": "missing", "reason": "Artifact bytes not found"}
        except Exception as exc:
            response = getattr(exc, "response", {})
            if isinstance(response, dict) and str(response.get("Error", {}).get("Code")) in {"404", "NoSuchKey", "NotFound"}:
                return {**result, "status": "missing", "reason": "Artifact object not found"}
            return {**result, "status": "unverified", "reason": type(exc).__name__ + ": " + str(exc)}
        result["observed_sha256"] = observed["sha256"]
        result["observed_size_bytes"] = observed["size_bytes"]
        if not result["expected_sha256"]:
            return {**result, "status": "unverified", "reason": "Legacy artifact has no expected checksum"}
        if observed["sha256"] != result["expected_sha256"] or (
            result["expected_size_bytes"] is not None and observed["size_bytes"] != result["expected_size_bytes"]
        ):
            return {**result, "status": "corrupt"}
        return {**result, "status": verified_status, "integrity": "verified"}

    def store_file(
        self,
        src_path: str | Path,
        *,
        artifact_type: str,
        profile_name: str = "",
        proposal_name: str = "",
        experiment_id: str = "",
        artifact_name: str | None = None,
        metadata: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        src = Path(src_path)
        artifact_id = str(uuid4())
        filename = artifact_name or src.name
        key = _artifact_key(profile_name, artifact_type, artifact_id, filename)
        log.info(
            "artifacts.store | Storing file artifact type=%r profile=%r proposal=%r experiment_id=%r src=%r",
            artifact_type,
            profile_name,
            proposal_name,
            experiment_id,
            str(src),
        )
        uri = ""
        location = _artifact_location(self.backend, key, uri)

        record = _artifact_record(
            artifact_id=artifact_id,
            artifact_type=artifact_type,
            storage_backend=self.backend.backend_name,
            uri=uri,
            storage_key=location.get("storage_key", ""),
            storage_bucket=location.get("storage_bucket", ""),
            storage_endpoint_url=location.get("storage_endpoint_url", ""),
            file_name=filename,
            profile_name=profile_name,
            proposal_name=proposal_name,
            experiment_id=experiment_id,
            sha256=_sha256_file(src),
            size_bytes=src.stat().st_size,
            mime_type=mimetypes.guess_type(filename)[0],
            metadata=metadata or {},
            tags=tags or [],
            extra=extra or {},
        )
        log.debug(
            "artifacts.store | Built file artifact record artifact_id=%r key=%r size_bytes=%d metadata_keys=%s",
            artifact_id,
            key,
            src.stat().st_size,
            sorted((metadata or {}).keys()),
        )
        return self._persist(key, record, src=src)

    def store_json(
        self,
        payload: dict[str, Any],
        *,
        artifact_type: str,
        profile_name: str = "",
        proposal_name: str = "",
        experiment_id: str = "",
        artifact_name: str = "artifact.json",
        metadata: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        artifact_id = str(uuid4())
        data = json.dumps(payload, indent=2, sort_keys=True, default=str).encode("utf-8")
        key = _artifact_key(profile_name, artifact_type, artifact_id, artifact_name)
        log.info(
            "artifacts.store | Storing json artifact type=%r profile=%r proposal=%r experiment_id=%r name=%r",
            artifact_type,
            profile_name,
            proposal_name,
            experiment_id,
            artifact_name,
        )
        uri = ""
        location = _artifact_location(self.backend, key, uri)

        record = _artifact_record(
            artifact_id=artifact_id,
            artifact_type=artifact_type,
            storage_backend=self.backend.backend_name,
            uri=uri,
            storage_key=location.get("storage_key", ""),
            storage_bucket=location.get("storage_bucket", ""),
            storage_endpoint_url=location.get("storage_endpoint_url", ""),
            file_name=artifact_name,
            profile_name=profile_name,
            proposal_name=proposal_name,
            experiment_id=experiment_id,
            sha256=hashlib.sha256(data).hexdigest(),
            size_bytes=len(data),
            mime_type="application/json",
            metadata=metadata or {},
            tags=tags or [],
            extra=extra or {},
        )
        log.debug(
            "artifacts.store | Built json artifact record artifact_id=%r key=%r size_bytes=%d metadata_keys=%s",
            artifact_id,
            key,
            len(data),
            sorted((metadata or {}).keys()),
        )
        return self._persist(key, record, data=data)

    def get(self, artifact_id: str) -> dict[str, Any] | None:
        return self.metadata_store.get(artifact_id)

    def find(self, filters: dict[str, Any], limit: int = 50) -> list[dict[str, Any]]:
        return self.metadata_store.find(filters, limit=limit)


def get_artifact_store(profile: dict[str, Any] | None = None) -> ArtifactStore:
    """Build the configured artifact store."""
    cfg = get_config()
    storage_cfg = (profile or {}).get("storage") or {}
    db_name, collection_name = _metadata_scope(cfg, storage_cfg)
    metadata_store = MongoArtifactMetadataStore(
        mongo_url=cfg.mongo_url,
        db_name=db_name,
        collection_name=collection_name,
    )

    backend_name = getattr(cfg, "artifact_store_backend", "filesystem")
    log.info(
        "artifacts.store | Building artifact store backend=%r metadata_db=%r collection=%r",
        backend_name,
        db_name,
        collection_name,
    )
    if backend_name == "s3":
        bucket = getattr(cfg, "s3_bucket", None)
        if not bucket:
            raise ValueError("artifact_store_backend='s3' requires s3_bucket to be configured")
        log.info(
            "artifacts.store | Using S3 artifact backend endpoint=%r bucket=%r prefix=%r secure=%r",
            getattr(cfg, "s3_endpoint_url", None),
            bucket,
            getattr(cfg, "s3_prefix", None) or "",
            bool(getattr(cfg, "s3_secure", True)),
        )
        backend = S3ArtifactBackend(
            bucket=bucket,
            prefix=getattr(cfg, "s3_prefix", None) or "",
            endpoint_url=getattr(cfg, "s3_endpoint_url", None),
            aws_access_key_id=getattr(cfg, "s3_access_key_id", None),
            aws_secret_access_key=getattr(cfg, "s3_secret_access_key", None),
            region_name=getattr(cfg, "s3_region_name", None),
            secure=bool(getattr(cfg, "s3_secure", True)),
        )
    else:
        log.info(
            "artifacts.store | Using filesystem artifact backend root=%r",
            str(Path(getattr(cfg, "artifact_store_root", "dev/artifacts")).resolve()),
        )
        backend = FilesystemArtifactBackend(Path(getattr(cfg, "artifact_store_root", "dev/artifacts")).resolve())
    spool = ArtifactSpool(dev_path("artifact_spool", str((profile or {}).get("name") or "default"))) if storage_cfg.get("durable_spool") else None
    return ArtifactStore(metadata_store=metadata_store, backend=backend, spool=spool)


def _artifact_key(profile_name: str, artifact_type: str, artifact_id: str, file_name: str) -> str:
    profile = _slug(profile_name or "default")
    kind = _slug(artifact_type or "artifact")
    return f"{profile}/{kind}/{artifact_id}/{file_name}"


def _artifact_record(
    *,
    artifact_id: str,
    artifact_type: str,
    storage_backend: str,
    uri: str,
    storage_key: str,
    storage_bucket: str,
    storage_endpoint_url: str,
    file_name: str,
    profile_name: str,
    proposal_name: str,
    experiment_id: str,
    sha256: str,
    size_bytes: int,
    mime_type: str | None,
    metadata: dict[str, Any],
    tags: list[str],
    extra: dict[str, Any],
) -> dict[str, Any]:
    record = {
        "artifact_id": artifact_id,
        "artifact_type": artifact_type,
        "storage_backend": storage_backend,
        "uri": uri,
        "storage_key": storage_key,
        "storage_bucket": storage_bucket,
        "storage_endpoint_url": storage_endpoint_url,
        "file_name": file_name,
        "format": Path(file_name).suffix.lstrip(".").lower(),
        "sha256": sha256,
        "size_bytes": size_bytes,
        "mime_type": mime_type,
        "profile_name": profile_name,
        "proposal_name": proposal_name,
        "experiment_id": experiment_id,
        "metadata": metadata,
        "tags": tags,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    conflicts = {key for key in extra if key in record and extra[key] != record[key]}
    if conflicts:
        raise ValueError(f"Artifact extra fields cannot overwrite framework-owned fields: {sorted(conflicts)}")
    return {**record, **extra}


def _s3_extra_args(path: Path) -> dict[str, Any]:
    content_type = mimetypes.guess_type(path.name)[0]
    return {"ContentType": content_type} if content_type else {}


def _artifact_location(backend: ArtifactBackend, key: str, uri: str) -> dict[str, str]:
    if isinstance(backend, S3ArtifactBackend):
        return {
            "storage_key": backend._object_key(key),
            "storage_bucket": backend.bucket,
            "storage_endpoint_url": backend.endpoint_url or "",
        }
    return {
        "storage_key": key,
        "storage_bucket": "",
        "storage_endpoint_url": "",
    }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _slug(value: str) -> str:
    normalized = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in value.strip())
    return "_".join(part for part in normalized.split("_") if part) or "artifact"


def _metadata_scope(cfg, storage_cfg):
    return (
        storage_cfg.get("artifacts_mongodb_db") or storage_cfg.get("mongodb_results_db") or getattr(cfg, "artifacts_db_name", "researcher_artifacts"),
        storage_cfg.get("artifacts_collection") or getattr(cfg, "artifacts_collection", "artifacts"),
    )


def _destination_identity(backend, metadata_store):
    """Stable hash of routing identity, without persisting connection secrets."""
    if isinstance(backend, FilesystemArtifactBackend):
        target = {"root": str(backend.root.resolve())}
    elif isinstance(backend, S3ArtifactBackend):
        target = {"bucket": backend.bucket, "prefix": backend.prefix, "endpoint": backend.endpoint_url}
    else:
        identity = getattr(backend, "storage_identity", None)
        if not callable(identity):
            raise ValueError("Durable custom artifact backend must declare storage_identity()")
        target = identity()
    if isinstance(metadata_store, MongoArtifactMetadataStore):
        # Hash the address so no URI credentials become durable spool metadata.
        registry = {"mongo": hashlib.sha256(metadata_store.mongo_url.encode()).hexdigest(),
                    "db": metadata_store.db_name, "collection": metadata_store.collection_name}
    else:
        identity = getattr(metadata_store, "storage_identity", None)
        if not callable(identity):
            raise ValueError("Durable custom artifact metadata store must declare storage_identity()")
        registry = identity()
    return hashlib.sha256(json.dumps([backend.backend_name, target, registry], sort_keys=True, default=str).encode()).hexdigest()


def _resolve_record(artifact_id, canonical, spool, *, unavailable=False, fallback=None):
    fallback = fallback or {}
    # A completed canonical record supersedes the stale cached local spool
    # URI. Preserve legacy payloads by returning a new view, not mutating refs.
    if canonical and canonical.get("storage_backend") != "local_spool":
        return {**canonical, "evidence_source": "canonical_metadata"}
    if spool:
        try:
            local = spool.resolve(artifact_id, allow_receipt=unavailable)
        except (OSError, ValueError, KeyError) as exc:
            integrity = "missing" if isinstance(exc, FileNotFoundError) else "corrupt" if isinstance(exc, (ValueError, KeyError)) else "unverified"
            return {**(canonical or fallback), "artifact_id": artifact_id, "uri": "", "integrity_status": integrity,
                    "error": f"Local artifact evidence unavailable: {exc}"}
        if local:
            return {**local, "evidence_source": local.get("evidence_source", "local_spool")}
    # A known registry miss (e.g. explicitly deleted) must not be revived from
    # a completed receipt. Keep any cached reference only as diagnostics.
    return {**(canonical or fallback), "artifact_id": artifact_id, "uri": "",
            "cached_uri": (canonical or fallback).get("uri"),
            "error": "Artifact metadata unavailable or missing; cached URI unverified"}


class ArtifactCatalog:
    """Read metadata for an explorer record without creating a blob backend."""

    @staticmethod
    def records(profile, refs, proposal_name):
        cfg = get_config()
        storage_cfg = profile.get("storage") or {}
        db_name, collection_name = _metadata_scope(cfg, storage_cfg)
        spool = ArtifactSpool(dev_path("artifact_spool", str(profile.get("name") or "default")))
        try:
            store = MongoArtifactMetadataStore(mongo_url=cfg.mongo_url, db_name=db_name, collection_name=collection_name)
        except Exception:
            store = None
        try:
            return ArtifactCatalog._lookup(store, profile, refs, proposal_name, spool=spool)
        finally:
            if store is not None:
                store.close()

    @staticmethod
    def _lookup(store, profile, refs, proposal_name, *, spool=None):
        refs_by_id = {str(ref["artifact_id"]): dict(ref) for ref in refs if isinstance(ref, dict) and ref.get("artifact_id")}
        artifact_ids = list(refs_by_id)
        records: list[dict[str, Any]] = []
        for artifact_id, ref in refs_by_id.items():
            unavailable = store is None
            try:
                canonical = store.get(artifact_id) if store is not None else None
            except Exception:
                canonical = None
                unavailable = True
            if canonical and canonical.get("profile_name") != profile["name"]:
                continue
            record = _resolve_record(artifact_id, canonical, spool, unavailable=unavailable, fallback=ref)
            if record.get("profile_name") in (None, "", profile["name"]):
                records.append(record)

        if proposal_name and store is not None:
            try:
                for record in store.find({"profile_name":profile["name"],"proposal_name":proposal_name}, limit=200):
                    artifact_id = str(record.get("artifact_id") or "")
                    if record.get("profile_name")==profile["name"] and artifact_id and artifact_id not in artifact_ids:
                        records.append(_resolve_record(artifact_id, record, spool))
                        artifact_ids.append(artifact_id)
            except Exception as exc:
                records.append({"proposal_name": proposal_name, "error": str(exc)})

        return records
