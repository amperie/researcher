"""Safe, dependency-free structured operation events and correlation context.

Providers receive correlation IDs through additive environment variables;
their request and response envelopes remain unchanged. Event payloads never
include requests, configuration, arbitrary exception messages or secrets.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import math
import os
import time
from uuid import uuid4

_FIELDS = ("campaign_id", "run_id", "trial_id", "stage", "attempt_id", "call_id", "worker_id")
_context = ContextVar("researcher_event_context", default={})
log = logging.getLogger("researcher.events")


def context():
    """Current context, falling back to correlation supplied by the parent."""
    return {**{k: os.environ["RESEARCHER_" + k.upper()] for k in _FIELDS
              if os.environ.get("RESEARCHER_" + k.upper())}, **_context.get()}


@contextmanager
def scope(**fields):
    clean = {key: str(value)[:160] for key, value in fields.items()
             if key in _FIELDS and value is not None and value != ""}
    token = _context.set({**context(), **clean})
    try:
        yield
    finally:
        _context.reset(token)


def environment():
    return {"RESEARCHER_" + key.upper(): val for key, val in context().items()}


def emit(operation, status, *, duration_ms=None, error_type=None, counts=None):
    event = {"event_version": 1, "operation": operation, "status": status,
             "timestamp": datetime.now(timezone.utc).isoformat(), **context()}
    if duration_ms is not None:
        event["duration_ms"] = round(duration_ms, 3)
    if error_type:
        event["error_type"] = error_type
    # Numeric resource observations are explicit: missing means unknown.
    if counts:
        allowed = {"input_tokens", "output_tokens", "total_tokens", "worker_free_mib",
                   "worker_total_mib", "worker_utilization_pct", "attempts",
                   "pending_projections", "failed_projections"}
        event["measurements"] = {k: v for k, v in counts.items()
                                 if k in allowed and type(v) in (int, float)
                                 and (type(v) is int or math.isfinite(v)) and 0 <= v <= 10**18}
    try:
        log.info(json.dumps(event, separators=(",", ":"), ensure_ascii=True),
                 extra={"researcher_event": event})
    except Exception:
        # Observability must not turn a completed external effect into a
        # failed call or reopen a fenced reservation. Sink failure is not a
        # business-operation failure; do not recursively log it.
        pass


class Operation:
    def __init__(self):
        self.status = "completed"
        self.measurements = {}

    def complete(self, status="completed", **measurements):
        self.status = status
        self.measurements.update(measurements)


@contextmanager
def span(operation, **fields):
    """Emit matched start/end/error events; caller may report semantic outcome."""
    with scope(**fields):
        start = time.monotonic()
        op = Operation()
        emit(operation, "started")
        try:
            yield op
        except BaseException as exc:
            emit(operation, "error", duration_ms=(time.monotonic() - start) * 1000,
                 error_type=type(exc).__name__)
            raise
        else:
            emit(operation, op.status, duration_ms=(time.monotonic() - start) * 1000,
                 counts=op.measurements)


def enable_stderr():
    """Opt-in standalone SDK logging; never write event JSON to provider stdout."""
    if any(getattr(handler, "name", None) == "researcher-json-events" for handler in log.handlers):
        return
    handler = logging.StreamHandler()
    handler.set_name("researcher-json-events")
    handler.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False
