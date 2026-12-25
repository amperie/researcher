"""Durable per-directory graph job reservation and lifecycle metadata.

The attempt owns its immutable job and payload files. Controller processes may
reopen the reservation, but may never silently replay an uncertain dispatch.
Only the supervisor that claimed an attempt can run its worker.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import time
from uuid import uuid4

from researcher.storage import FileStore


CONTROL_FILE = "runner-control.json"
TERMINAL_STATUSES = {"succeeded", "failed", "timed_out", "cancelled"}


@contextmanager
def directory_lock(root: Path):
    """An OS-owned advisory lock, automatically released on controller death."""
    with FileStore.stream(root / ".runner.lock", "a+b") as file:
        if os.name == "nt":
            import msvcrt

            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(file.fileno(), fcntl.LOCK_UN)


def digest(spec, payload):
    # Canonicalize the same JSON-representable values persisted by FileStore.
    content = json.loads(json.dumps({"spec": spec, "payload": payload}, default=str))
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _timestamp():
    return datetime.now(UTC).isoformat()


def _phase(record, phase, error=None):
    return {**record, "status": phase, "error": error, "updated_at": _timestamp()}


def process_identity(pid: int) -> dict | None:
    """Linux process identity, including boot epoch and kernel start tick.

    Other platforms can still use cooperative cancellation; no PID-based
    liveness or signals are inferred when this evidence is unavailable.
    """
    try:
        stat = FileStore.text(Path(f"/proc/{pid}/stat"))
        fields = stat.rsplit(")", 1)[1].split()
        boot = FileStore.text(Path("/proc/sys/kernel/random/boot_id")).strip()
        if fields[0] == "Z":
            return None
        return {"pid": pid, "boot_id": boot, "start_tick": fields[19]}
    except (OSError, ValueError, IndexError):
        return None


def process_alive(identity: dict | None) -> bool | None:
    if not identity:
        return None
    try:
        boot = FileStore.text(Path("/proc/sys/kernel/random/boot_id")).strip()
    except OSError:
        return None
    if boot != identity.get("boot_id"):
        return False
    return process_identity(int(identity["pid"])) == identity


class JobControl:
    """A small atomic metadata ledger adjacent to unchanged v1 job files."""

    def __init__(self, root):
        self.root = Path(root).resolve()
        self.path = self.root / CONTROL_FILE

    def load(self):
        if not self.path.exists():
            return None
        for attempt in range(4):
            try:
                return FileStore.load(self.path)
            except PermissionError:
                # Windows may briefly deny a read during atomic ledger replacement.
                if os.name != "nt" or attempt == 3:
                    raise
                time.sleep(0.01)

    def _save(self, state):
        # Ledger is authoritative; status.json is the legacy projection. If the
        # latter write is interrupted, report() reads the durable ledger.
        FileStore.snapshot(self.path, state)
        FileStore.snapshot(self.root / "status.json", state["record"])

    def reserve(self, spec, payload, record, *, implicit_id=False):
        """Return (state, is_new); exact replay reattaches, different work conflicts."""
        with directory_lock(self.root):
            existing = self.load()
            if existing is not None:
                effective = {**spec, "job_id": existing["record"]["job_id"]} if implicit_id else spec
                if existing["digest"] != digest(effective, payload):
                    raise ValueError("Job directory already owns different work; choose a new job_id/job_dir for a new attempt")
                # Never infer safe replay from an absent/corrupt job spec.
                return existing, False
            status_file = self.root / "status.json"
            if status_file.exists() or (self.root / "job.json").exists():
                # Existing v1 jobs are observable but cannot be safely submitted
                # again; they were created without a durable attempt identity.
                raise ValueError("Legacy job directory already exists; observe it or select a new job directory")
            attempt_id = uuid4().hex
            spec = {**spec, "job_id": record["job_id"]}
            state = {"schema_version": 1, "attempt_id": attempt_id,
                     "digest": digest(spec, payload), "created": time.time(),
                     "claimed": False, "worker_claimed": False, "supervisor": None,
                     "cancel_requested": False, "record": {**record, "attempt_id": attempt_id}}
            # Reserve before exposing spec/payload and before any external call.
            # A crash in this window means unknown, never a second dispatch.
            self._save(state)
            FileStore.snapshot(self.root / "job.json", spec)
            FileStore.snapshot(self.root / "payload.json", payload)
            return state, True

    def verify_handle(self, handle):
        state = self.load()
        if state is not None:
            if handle.get("job_id") not in (None, state["record"]["job_id"]):
                raise ValueError("Job id does not match durable reservation")
            if handle.get("attempt_id") not in (None, state["attempt_id"]):
                raise ValueError("Attempt id does not match durable reservation")
        return state

    def change(self, attempt_id, fn):
        with directory_lock(self.root):
            state = self.load()
            if state is None or state["attempt_id"] != attempt_id:
                raise ValueError("Attempt does not match durable reservation")
            updated = fn(state)
            if updated is not None:
                self._save(updated)
                return updated
            return state

    def claim(self, attempt_id):
        def claim(state):
            if state["claimed"] or state["record"]["status"] in TERMINAL_STATUSES:
                return None
            state["claimed"] = True
            state["supervisor"] = process_identity(os.getpid())
            state["claim_nonce"] = nonce
            return state

        nonce = uuid4().hex
        return self.change(attempt_id, claim).get("claim_nonce") == nonce

    def claim_worker(self, attempt_id):
        def claim(state):
            if (not state["claimed"] or state["worker_claimed"] or state["cancel_requested"]
                    or state["record"]["status"] in TERMINAL_STATUSES):
                return None
            state["worker_claimed"] = True
            state["worker_nonce"] = nonce
            state["record"] = _phase(state["record"], "running")
            return state

        nonce = uuid4().hex
        return self.change(attempt_id, claim).get("worker_nonce") == nonce

    def cancel(self, attempt_id):
        def cancel(state):
            if state["record"]["status"] in TERMINAL_STATUSES:
                return None
            state["cancel_requested"] = True
            if state["claimed"]:
                state["record"] = _phase(state["record"], "cancelling")
            else:
                # The reservation fence prevents any later supervisor claim.
                state["record"] = _phase(state["record"], "cancelled")
            return state
        return self.change(attempt_id, cancel)

    def finish(self, attempt_id, phase, error=None, result=None):
        def finish(state):
            if state["record"]["status"] in TERMINAL_STATUSES:
                return None
            if phase == "succeeded":
                FileStore.snapshot(self.root / "result.json", result)
            state["record"] = _phase(state["record"], phase, error)
            return state
        return self.change(attempt_id, finish)

    def update(self, attempt_id, values):
        return self.change(attempt_id, lambda state: {**state, **values})

    def sync_remote(self, attempt_id, remote):
        """Import a remote observation without changing local identity/paths."""
        def sync(state):
            record = state["record"]
            if record["status"] in TERMINAL_STATUSES:
                return None
            if remote.get("job_id") != record["job_id"] or remote.get("attempt_id") not in (None, attempt_id):
                raise ValueError("Remote result belongs to a different job")
            phase = remote.get("status")
            if phase in {"submitted", "running"} and record["status"] == "cancelling":
                return None
            prior_revision = record.get("runner_revision")
            remote_revision = remote.get("runner_revision")
            if isinstance(prior_revision, int) and isinstance(remote_revision, int) and remote_revision < prior_revision:
                return None
            if phase == "succeeded":
                if "result" not in remote:
                    raise ValueError("Remote success missing result evidence")
                FileStore.snapshot(self.root / "result.json", remote["result"])
            if phase not in {"submitted", "running", "cancelling", "unknown", *TERMINAL_STATUSES}:
                raise ValueError(f"Unsupported remote phase {phase!r}")
            # Keep control records raw-v1 compatible, including the optional
            # inline remote result, while retaining local paths and attempt ID.
            owned = ("job_id", "job_dir", "runner", "result_path", "stdout_path", "stderr_path", "attempt_id")
            state["record"] = {**record, **remote, **{key: record[key] for key in owned}}
            return state
        return self.change(attempt_id, sync)

    def observed(self, state, *, startup_grace=5):
        record = dict(state["record"])
        if record["status"] == "succeeded" and not (self.root / "result.json").exists():
            return {**record, "status": "unknown", "error": "Success recorded but result is missing"}
        if record["status"] in TERMINAL_STATUSES:
            return record
        if state["claimed"]:
            if process_alive(state.get("supervisor")) is False:
                return {**record, "status": "unknown", "error": "Supervisor lost; external effects and descendants cannot be verified; do not replay"}
        elif time.time() - state["created"] > startup_grace:
            return {**record, "status": "unknown", "error": "Dispatch reserved but supervisor has not attested; do not replay"}
        return record
