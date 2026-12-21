"""Durable local outbox; a manifest is published only after payload fsync."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path
from uuid import uuid4


def atomic_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with temp.open("wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        if os.name != "nt":
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        temp.unlink(missing_ok=True)


def atomic_json(path: Path, value: dict) -> None:
    atomic_bytes(path, json.dumps(value, indent=2, default=str, allow_nan=False).encode())


class ArtifactSpool:
    def __init__(self, root: Path):
        self.root = root

    def stage(self, key, record, *, src=None, data=None):
        folder = self.root / record["artifact_id"]
        folder.mkdir(parents=True, exist_ok=False)
        payload = folder / "payload"
        if src is not None:
            with Path(src).open("rb") as reader, payload.open("wb") as writer:
                shutil.copyfileobj(reader, writer)
                writer.flush()
                os.fsync(writer.fileno())
        else:
            atomic_bytes(payload, data)
        if self.digest(payload) != record["sha256"]:
            raise ValueError("Artifact changed during staging")
        atomic_json(folder / "manifest.json", {"key": key, "record": record})
        return folder

    @staticmethod
    def digest(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    def deliver(self, folder, backend, metadata, location):
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        record = manifest["record"]
        payload = folder / "payload"
        if self.digest(payload) != record["sha256"]:
            raise ValueError("Artifact spool checksum mismatch")
        key = manifest["key"]
        uri = backend.put_file(payload, key)
        remote = {**record, **location(backend, key, uri), "uri": uri,
                  "storage_backend": backend.backend_name, "upload_status": "uploaded"}
        metadata.put(remote)
        # Retain the local manifest until metadata is committed. A retry is idempotent.
        shutil.rmtree(folder)
        return remote

    def flush(self, backend, metadata, location):
        errors = []
        for manifest in sorted(self.root.glob("*/manifest.json")):
            try:
                self.deliver(manifest.parent, backend, metadata, location)
            except Exception as exc:
                errors.append(f"{manifest.parent.name}: {exc}")
        return errors
