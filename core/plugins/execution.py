"""Framework-owned external task execution API.

Adapters provide task specs. The framework decides whether to run them inline,
through the durable local-process runner, or through Ray.
"""
from __future__ import annotations

from researcher.storage import FileStore
import json
import os
from pathlib import Path
import time
from typing import Any

from configs.config import get_config
from core.plugins.external_tasks import build_pythonpath, call_external_task, TaskTimeout
from core.plugins.runner_control import directory_lock, digest, process_identity, process_alive
from core.plugins.job_runner import TERMINAL_STATUSES, get_runner
from researcher.execution.lifecycle import BackendCapabilities, JobObservation, LifecycleState, UnsupportedControl
from core.utils.logger import get_logger


log = get_logger(__name__)


def runner_name(profile: dict[str, Any], purpose: str, default: str = "sync") -> str:
    execution = profile.get("execution") or {}
    raw = str(
        execution.get(f"{purpose}_runner")
        or execution.get("runner")
        or default
    ).strip().lower()
    alias_map = {
        "sync": "sync",
        "inline": "sync",
        "subprocess": "sync",
        "async": "local_process",
        "local_process": "local_process",
        "local-process": "local_process",
        "ray": "ray",
    }
    return alias_map.get(raw, default)


class SyncRunner:
    """Inline bridge backend. Its caller owns the live process and deadline.

    A synchronous submit returns a completed handle. Cross-process cancellation
    of an in-flight synchronous task is not available through that handle.
    """
    capabilities = BackendCapabilities(recover=True, reason="Inline task lifetime belongs to the invoking caller")

    @staticmethod
    def run(spec):
        return call_external_task(
            str(spec["task_path"]), dict(spec.get("payload") or {}),
            python=str(spec["python"]), timeout=int(spec.get("timeout") or get_config().experiment_timeout_seconds),
            plugin_name=str(spec.get("plugin_name") or "framework"),
            logger_prefixes=list(spec.get("logger_prefixes") or []), cwd=spec.get("cwd"),
            pythonpath_entries=list(spec.get("pythonpath_entries") or []), env_overrides=dict(spec.get("env") or {}), log=log,
        )

    def submit(self, spec):
        return _run_sync_job(spec)

    def report(self, job):
        from core.plugins.job_runner import _read_durable_status
        path = Path(str(job["job_dir"])) / "status.json"
        if path.exists():
            current = _read_durable_status(job)
            if (job.get("job_id") not in (None, current.get("job_id"))
                    or (job.get("attempt_id") is not None and current.get("attempt_id") != job.get("attempt_id"))):
                raise ValueError("Synchronous job directory no longer matches handle")
            if current.get("status") == "running" and current.get("attempt_id"):
                metadata_path = path.parent / "sync-attempt.json"
                metadata = FileStore.load(metadata_path) if metadata_path.exists() else None
                if (metadata is None or metadata.get("attempt_id") != current["attempt_id"]
                        or process_alive(metadata.get("owner")) is False):
                    return {**current, "status": "unknown", "error": "Synchronous task owner lost or unattested; do not replay"}
            return current
        return job

    check = report
    recover = report

    def observe(self, job):
        return JobObservation.from_record(self.report(job), status_key="status")

    def cancel(self, job):
        current = self.report(job)
        if current.get("status") in TERMINAL_STATUSES:
            return current
        raise UnsupportedControl("Synchronous task process is owned by its invoking caller")


def _backend(mode):
    return SyncRunner() if mode == "sync" else get_runner(mode)


def _job_backend(job, profile, purpose, default_runner):
    return _backend(str(job.get("runner") or runner_name(profile, purpose, default_runner=default_runner)))


def run_task(task_spec: dict[str, Any], profile: dict[str, Any], purpose: str, *, default_runner: str = "sync") -> dict[str, Any]:
    mode = runner_name(profile, purpose, default=default_runner)
    if mode == "sync":
        return SyncRunner.run({**task_spec, "plugin_name": task_spec.get("plugin_name") or profile.get("name") or "framework"})

    job = submit_task(task_spec, profile, purpose, default_runner=default_runner)
    timeout = int(task_spec.get("timeout") or get_config().experiment_timeout_seconds)
    poll_seconds = max(0.05, float(((profile.get("execution") or {}).get("poll_interval_seconds")) or 1))
    deadline = time.monotonic() + timeout + 5
    try:
        while True:
            checked = check_task(job, profile, purpose, default_runner=default_runner)
            state = JobObservation.from_record(checked, status_key="status").state
            if state.terminal:
                if state is not LifecycleState.SUCCEEDED:
                    raise RuntimeError(str(checked.get("error") or f"Task failed with status {checked.get('status')}"))
                return read_task_result(checked)
            if time.monotonic() >= deadline:
                try:
                    control = cancel_task(job, profile, purpose, default_runner=default_runner)
                    reason = f"Cancellation status: {control.get('status')}"
                except UnsupportedControl as exc:
                    reason = f"Cancellation not verified: {exc}"
                raise RuntimeError(f"Task {task_spec.get('task_path')!r} timed out after {timeout} seconds; {reason}")
            time.sleep(min(poll_seconds, max(0, deadline - time.monotonic())))
    except KeyboardInterrupt:
        try:
            cancel_task(job, profile, purpose, default_runner=default_runner)
        except Exception as exc:
            log.warning("Task cancellation on interrupt could not be verified: %s", exc)
        raise


def submit_task(task_spec: dict[str, Any], profile: dict[str, Any], purpose: str, *, default_runner: str = "local_process") -> dict[str, Any]:
    mode = runner_name(profile, purpose, default=default_runner)
    return _backend(mode).submit(_job_spec(task_spec, mode))


def check_task(job: dict[str, Any], profile: dict[str, Any], purpose: str, *, default_runner: str = "local_process") -> dict[str, Any]:
    return _job_backend(job, profile, purpose, default_runner).report(job)


def observe_task(job, profile, purpose, *, default_runner="local_process") -> JobObservation:
    return _job_backend(job, profile, purpose, default_runner).observe(job)


def cancel_task(job, profile, purpose, *, default_runner="local_process") -> dict[str, Any]:
    return _job_backend(job, profile, purpose, default_runner).cancel(job)


def recover_task(job, profile, purpose, *, default_runner="local_process") -> dict[str, Any]:
    return _job_backend(job, profile, purpose, default_runner).recover(job)


def read_task_result(job: dict[str, Any]) -> dict[str, Any]:
    if job.get("status") not in (None, "succeeded"):
        raise ValueError("Cannot read result from a task without successful completion")
    path = Path(str(job["result_path"]))
    return FileStore.load(path)


def _job_spec(task_spec: dict[str, Any], mode: str) -> dict[str, Any]:
    spec = dict(task_spec)
    env = dict(spec.get("env") or {})
    pythonpath = build_pythonpath(
        list(spec.get("pythonpath_entries") or []),
        existing_pythonpath=str(env.get("PYTHONPATH") or os.environ.get("PYTHONPATH", "")),
    )
    if pythonpath:
        env["PYTHONPATH"] = pythonpath
    if spec.get("plugin_name"):
        env.setdefault("RESEARCH_PLUGIN_LOG", str(spec["plugin_name"]))
    if spec.get("logger_prefixes"):
        env.setdefault("RESEARCH_PLUGIN_LOGGERS", ",".join(spec["logger_prefixes"]))
    spec["env"] = env
    spec["runner"] = mode
    return spec


def _run_sync_job(job_spec: dict[str, Any]) -> dict[str, Any]:
    job_dir = Path(str(job_spec["job_dir"])).resolve()
    job_dir.mkdir(parents=True, exist_ok=True)
    payload = dict(job_spec.get("payload") or {})
    fingerprint = digest(job_spec, payload)
    from uuid import uuid4
    job = {
        "job_id": job_spec["job_id"],
        "job_dir": str(job_dir),
        "runner": "sync",
        "status": "running",
        "attempt_id": uuid4().hex,
        "task_path": job_spec.get("task_path"),
        "proposal_name": job_spec.get("proposal_name"),
        "stage": job_spec.get("stage"),
    }
    next_dir = None
    with directory_lock(job_dir):
        status_path = job_dir / "status.json"
        current = FileStore.load(status_path) if status_path.exists() else None
        if current is not None and current.get("status") not in TERMINAL_STATUSES:
            raise RuntimeError("Synchronous task already active or uncertain; no duplicate submission")
        prior_path = job_dir / "sync-attempt.json"
        prior = FileStore.load(prior_path) if prior_path.exists() else None
        if prior and prior.get("fingerprint") == fingerprint and current is not None:
            return current
        if (job_dir / "runner-control.json").exists():
            raise ValueError("Managed async directory cannot be reused for synchronous work")
        if current is not None:
            # Legacy sync explicitly allowed changed inputs at the same job
            # directory. Preserve the call by allocating a deterministic new
            # generation rather than overwriting historical result evidence.
            next_dir = job_dir / "attempts" / fingerprint
        else:
            _write_json(status_path, job)
            _write_json(prior_path, {"fingerprint": fingerprint, "attempt_id": job["attempt_id"],
                                      "owner": process_identity(os.getpid())})
            _write_json(job_dir / "job.json", {**job_spec, "payload": None})
            _write_json(job_dir / "payload.json", payload)
    if next_dir is not None:
        return _run_sync_job({**job_spec, "job_dir": str(next_dir)})
    try:
        result = SyncRunner.run(job_spec)
        result_path = job_dir / "result.json"
        _write_json(result_path, result)
        job.update({
            "status": "succeeded",
            "result_path": str(result_path),
            "stdout_path": str(job_dir / "stdout.log"),
            "stderr_path": str(job_dir / "stderr.log"),
        })
    except KeyboardInterrupt:
        job.update(status="cancelled", error="Interrupted invoking caller")
        with directory_lock(job_dir):
            _write_json(job_dir / "status.json", job)
        raise
    except Exception as exc:
        job.update({
            "status": "failed",
            "error": f"{type(exc).__name__}: {exc}",
            "stdout_path": str(job_dir / "stdout.log"),
            "stderr_path": str(job_dir / "stderr.log"),
        })
        if isinstance(exc, TaskTimeout):
            job["termination_reason"] = "timeout"
    with directory_lock(job_dir):
        _write_json(job_dir / "status.json", job)
    return job


def _write_json(path: Path, value: Any) -> None:
    FileStore.snapshot(path, value)
