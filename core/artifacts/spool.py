"""Durable immutable artifact evidence and independent delivery projection.

A staged payload and manifest are the local canonical evidence until upload
and metadata commit are both acknowledged. The remote key is stable across
retries. A completed receipt permits reattachment and read-side resolution
without republishing or rewriting historic references.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
import shutil
import time
from pathlib import Path
from uuid import uuid4

from researcher.storage import FileStore


def _fsync_directory(path):
    if os.name != "nt":
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def atomic_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with temp.open("wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        _fsync_directory(path.parent)
    finally:
        temp.unlink(missing_ok=True)


def atomic_copy(src: Path, dest: Path) -> None:
    """Stream a file into a sibling temporary path and publish it atomically."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = dest.with_name(f".{dest.name}.{uuid4().hex}.tmp")
    try:
        with src.open("rb") as reader, temp.open("wb") as writer:
            shutil.copyfileobj(reader, writer, length=1024 * 1024)
            writer.flush()
            os.fsync(writer.fileno())
        os.replace(temp, dest)
        _fsync_directory(dest.parent)
    finally:
        temp.unlink(missing_ok=True)


def atomic_json(path: Path, value: dict) -> None:
    atomic_bytes(path, json.dumps(value, indent=2, default=str, allow_nan=False).encode())


def _record_hash(record):
    data = json.loads(json.dumps(record, default=str, allow_nan=False))
    return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


class ArtifactSpool:
    def __init__(self, root: Path):
        self.root = Path(root)

    def _id(self, artifact_id):
        value = str(artifact_id)
        if not value or value in {".", ".."} or value.startswith(".") or Path(value).name != value or "\\" in value:
            raise ValueError("Invalid artifact ID")
        return value

    @contextmanager
    def _lock(self, artifact_id):
        # Lives outside the removable payload directory. Concurrent flushers
        # and producers acquire the same lock even after completion.
        path = self.root / ".locks" / self._id(artifact_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a+b") as fh:
            if os.name == "nt":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

    def _receipt(self, artifact_id):
        return self.root / ".receipts" / f"{self._id(artifact_id)}.json"

    def _tombstone(self, artifact_id):
        return self.root / ".tombstones" / f"{self._id(artifact_id)}.json"

    def begin_delete(self, artifact_id):
        """Fence completed receipts before an explicit maintenance deletion.

        A lost delete acknowledgement cannot safely revive old receipt URIs.
        Do not create a spool on deletion of an ordinary non-spooled artifact.
        """
        artifact_id = self._id(artifact_id)
        if not self.root.exists():
            return
        with self._lock(artifact_id):
            if (self.root / artifact_id).exists():
                raise ValueError("Artifact still has pending spool evidence")
            if self._receipt(artifact_id).exists():
                atomic_json(self._tombstone(artifact_id), {"artifact_id": artifact_id, "status": "deletion_requested"})

    def stage(self, key, record, *, src=None, data=None, target=None):
        artifact_id = self._id(record["artifact_id"])
        if (src is None) == (data is None):
            raise ValueError("Provide exactly one artifact payload")
        folder = self.root / artifact_id
        identity = {"key": key, "record_hash": _record_hash(record), "target": target}
        with self._lock(artifact_id):
            if self._tombstone(artifact_id).exists():
                raise ValueError("Artifact was marked for deletion")
            receipt = self._receipt(artifact_id)
            if receipt.exists():
                prior = FileStore.load(receipt)
                if prior["identity"] != identity:
                    raise ValueError("Artifact ID already belongs to different evidence")
                return folder
            if folder.exists():
                prior = self._manifest(folder)
                if self._identity(prior) != identity:
                    raise ValueError("Artifact ID already belongs to different evidence")
                self._verify_payload(folder, prior["record"])
                return folder
            staged = self.root / f".stage-{uuid4().hex}"
            staged.mkdir()
            try:
                payload = staged / "payload"
                if src is not None:
                    atomic_copy(Path(src), payload)
                else:
                    atomic_bytes(payload, data)
                self._verify_payload(staged, record, message="Artifact changed during staging")
                manifest = {"schema_version": 1, "key": key, "record": record,
                            "record_hash": identity["record_hash"], "target": target,
                            "delivery": {"status": "pending", "attempts": 0}}
                atomic_json(staged / "manifest.json", manifest)
                # A half-copied staging dir never becomes discoverable evidence.
                os.rename(staged, folder)
                _fsync_directory(self.root)
            finally:
                if staged.exists():
                    shutil.rmtree(staged)
        return folder

    @staticmethod
    def digest(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    def _verify_payload(self, folder, record, message="Artifact spool checksum mismatch"):
        payload = folder / "payload"
        if self.digest(payload) != record["sha256"] or (
                record.get("size_bytes") is not None and payload.stat().st_size != record["size_bytes"]
        ):
            raise ValueError(message)

    def _manifest(self, folder):
        manifest = FileStore.load(folder / "manifest.json")
        if manifest.get("record_hash") and manifest["record_hash"] != _record_hash(manifest["record"]):
            raise ValueError("Artifact spool manifest checksum mismatch")
        if manifest["record"]["artifact_id"] != folder.name:
            raise ValueError("Artifact identity does not match spool directory")
        return manifest

    @staticmethod
    def _identity(manifest):
        return {"key": manifest["key"], "record_hash": manifest.get("record_hash") or _record_hash(manifest["record"]),
                "target": manifest.get("target")}

    def _pending_record(self, folder, manifest):
        delivery = manifest.get("delivery") or {}
        return {**manifest["record"], "uri": str((folder / "payload").resolve()),
                "storage_backend": "local_spool", "upload_status": "pending",
                "projection_status": delivery.get("status", "pending"),
                "projection_attempts": delivery.get("attempts", 0),
                **({"projection_error": delivery["error"]} if delivery.get("error") else {})}

    def resolve(self, artifact_id, *, allow_receipt=False):
        """Resolve a raw artifact ID locally; no upload or metadata writes."""
        artifact_id = self._id(artifact_id)
        folder = self.root / artifact_id
        if self._tombstone(artifact_id).exists():
            return None
        if folder.exists():
            try:
                manifest = self._manifest(folder)
                self._verify_payload(folder, manifest["record"])
                return self._pending_record(folder, manifest)
            except FileNotFoundError:
                if folder.exists():
                    raise
                # A concurrent completed delivery removed the payload.
        receipt = self._receipt(artifact_id)
        if allow_receipt and receipt.exists():
            record = FileStore.load(receipt)["record"]
            if not self._tombstone(artifact_id).exists():
                return {**record, "evidence_source": "spool_receipt"}
        return None

    def deliver(self, folder, backend, metadata, location, *, target=None, respect_backoff=False, return_pending=False):
        folder = Path(folder)
        artifact_id = self._id(folder.name)
        with self._lock(artifact_id):
            if self._tombstone(artifact_id).exists():
                raise ValueError("Artifact was marked for deletion")
            receipt = self._receipt(artifact_id)
            if receipt.exists():
                prior = FileStore.load(receipt)
                # Receipt is evidence of a prior successful commit, not a
                # command to republish a record that might since be deleted.
                if prior["identity"].get("target") not in (None, target):
                    raise ValueError("Artifact spool destination changed")
                if folder.exists():
                    if self._identity(self._manifest(folder)) != prior["identity"]:
                        raise ValueError("Spool receipt and manifest identities disagree")
                    shutil.rmtree(folder)
                return prior["record"]
            manifest = self._manifest(folder)
            if manifest.get("target") is not None and manifest["target"] != target:
                raise ValueError("Artifact spool destination changed")
            record = manifest["record"]
            self._verify_payload(folder, record)
            delivery = manifest.setdefault("delivery", {"status": "pending", "attempts": 0})
            if respect_backoff and time.time() < delivery.get("retry_at", 0):
                return self._pending_record(folder, manifest)
            delivery["attempts"] += 1
            try:
                remote = delivery.get("remote")
                if remote is None:
                    key = manifest["key"]
                    typed = getattr(backend, "put_file_with_type", None)
                    uri = typed(folder / "payload", key, record.get("mime_type")) if callable(typed) else backend.put_file(folder / "payload", key)
                    remote = {**record, **location(backend, key, uri), "uri": uri,
                              "storage_backend": backend.backend_name, "upload_status": "uploaded",
                              "projection_status": "completed", "projection_attempts": delivery["attempts"]}
                    delivery.update(status="blob_uploaded", remote=remote)
                    # Persist acknowledgement before metadata commit. Retrying a
                    # metadata-only failure need not upload the same bytes twice.
                    atomic_json(folder / "manifest.json", manifest)
                remote = {**remote, "projection_attempts": delivery["attempts"]}
                metadata.put(remote)
                atomic_json(receipt, {"identity": self._identity(manifest), "record": remote})
            except Exception as exc:
                delivery.update(status="failed", error=f"{type(exc).__name__}: {exc}",
                                retry_at=time.time() + min(300, 2 ** min(delivery["attempts"], 8)))
                atomic_json(folder / "manifest.json", manifest)
                pending = self._pending_record(folder, manifest)
                # No separate caller-side write: that could race another
                # successful flush and overwrite completed metadata with stale
                # local-spool URIs. Do not downgrade a known completion.
                try:
                    put_pending = getattr(metadata, "put_pending", None)
                    if callable(put_pending):
                        put_pending(pending)
                    elif delivery.get("remote") is None:
                        # Legacy metadata adapters without an atomic
                        # set-if-absent method may only receive pending when
                        # no metadata completion has yet been attempted.
                        get_record = getattr(metadata, "get", None)
                        if callable(get_record) and get_record(artifact_id) is None:
                            metadata.put(pending)
                except Exception:
                    # Durable local evidence is still available for replay.
                    pass
                if return_pending:
                    return pending
                raise
            # Payload may only be released after both remote bytes and
            # canonical metadata have acknowledged commit and receipt is durable.
            shutil.rmtree(folder)
            _fsync_directory(self.root)
            return remote

    def pending(self):
        """Inspect pending/failed intents and incomplete staging without writes."""
        if not self.root.exists():
            return []
        rows = []
        for folder in sorted(self.root.iterdir()):
            if not folder.is_dir() or folder.name in {".locks", ".receipts", ".tombstones"}:
                continue
            if folder.name.startswith(".stage-"):
                rows.append({"artifact_id": folder.name, "status": "incomplete_staging"})
                continue
            try:
                manifest = self._manifest(folder)
                delivery = manifest.get("delivery") or {}
                # Do not expose the payload or destination credentials in list.
                rows.append({"artifact_id": folder.name, "storage_key": manifest["record"].get("storage_key", manifest["key"]),
                             "sha256": manifest["record"]["sha256"], "status": delivery.get("status", "pending"),
                             "attempts": delivery.get("attempts", 0), "retry_at": delivery.get("retry_at"),
                             **({"error": delivery["error"]} if delivery.get("error") else {})})
            except (OSError, ValueError, KeyError) as exc:
                if folder.exists():  # concurrent completed delivery may have removed it
                    rows.append({"artifact_id": folder.name, "status": "unreadable", "error": str(exc)})
        return rows

    def flush(self, backend, metadata, location, *, target=None, respect_backoff=False, dry_run=False):
        if dry_run:
            return self.pending()
        errors = []
        for manifest in sorted(self.root.glob("*/manifest.json")):
            try:
                self.deliver(manifest.parent, backend, metadata, location, target=target, respect_backoff=respect_backoff)
            except Exception as exc:
                errors.append(f"{manifest.parent.name}: {exc}")
        return errors
