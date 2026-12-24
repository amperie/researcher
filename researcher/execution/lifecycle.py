"""Runtime-independent observations without changing legacy wire dictionaries.

The execution queue and graph task runners have different persistence and
control mechanisms. A normalized status is not permission to control a job.
"""
from dataclasses import dataclass
from enum import Enum
from typing import Mapping, Protocol, TypeVar


class LifecycleState(str, Enum):
    QUEUED = "queued"
    BLOCKED = "blocked"
    RUNNING = "running"
    CANCELLING = "cancelling"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"

    @property
    def terminal(self) -> bool:
        return self in (self.SUCCEEDED, self.FAILED, self.CANCELLED)


@dataclass(frozen=True)
class JobObservation:
    id: str | None
    state: LifecycleState
    raw_status: str
    reason: str | None = None

    @classmethod
    def from_record(cls, record: Mapping, *, status_key: str | None = None) -> "JobObservation":
        raw = str((record.get(status_key) if status_key else record.get("state") or record.get("status")) or "unknown")
        normalized = {"submitted": "queued", "timed_out": "failed"}.get(raw, raw)
        if normalized == "queued" and record.get("dependency_status") == "blocked":
            normalized = "blocked"
        try:
            state = LifecycleState(normalized)
        except ValueError:
            state = LifecycleState.UNKNOWN
        reason = record.get("blocked_reason") or record.get("error") or ("Task timed out" if raw == "timed_out" else None)
        return cls(record.get("id") or record.get("job_id"), state, raw, str(reason) if reason else None)


Request = TypeVar("Request", contravariant=True)
Handle = TypeVar("Handle")


class ExecutionBackend(Protocol[Request, Handle]):
    """Shared minimal submit/observe boundary. Claims remain runtime-owned."""
    def submit(self, request: Request) -> Handle: ...
    def observe(self, handle: Handle) -> JobObservation: ...


class ControlledBackend(Protocol[Handle]):
    """Optional control capability; not implied by submission or observation."""
    def cancel(self, handle: Handle) -> Handle: ...
    def recover(self, handle: Handle) -> Handle: ...
