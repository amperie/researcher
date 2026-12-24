"""Durable local job runner for long-running plugin tasks.

The runner stores each job in a directory:

    job.json      immutable task spec
    payload.json  callable payload
    status.json   submitted/running/succeeded/failed metadata
    result.json   task return value on success
    stdout.log    worker stdout
    stderr.log    worker stderr and exception traces

The public shape is small so different backends can implement the same
submit/check methods. This module currently provides local-process and Ray
runners.
"""
from __future__ import annotations

from researcher.storage import FileStore
import argparse
import importlib
import json
import os
import signal
import threading
from core.utils.stdio import command_parts, worker_env
import subprocess
import sys
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

from configs.config import get_config
from core.plugins.external_tasks import call_external_task, TaskCancelled, TaskTimeout
from core.plugins.runner_control import JobControl, TERMINAL_STATUSES, process_alive
from core.plugins.managed_process import child_options, child_environment, has_exited, stop_child, reap_completed, supervisor_parent_death_options
from researcher.execution.lifecycle import BackendCapabilities, JobObservation, UnsupportedControl
from core.plugins.task_runner import load_callable
from core.utils.logger import get_logger, setup_plugin_file_logging, setup_logging


log = get_logger("core.plugins.job_runner")
_JOB_STORE_ACTOR_NAME = "researcher_framework_job_store"
# Project root — always use this as the worker cwd so that
# configs/config.yaml is resolvable and the framework's Python packages are importable.
_ROOT = Path(__file__).resolve().parents[2]
_LOG_CONFIG_PATH = str((_ROOT / "configs" / "config.yaml").resolve())


class JobRunner(Protocol):
    @property
    def capabilities(self) -> BackendCapabilities: ...

    def submit(self, spec: dict[str, Any]) -> dict[str, Any]: ...
    def check(self, job: dict[str, Any]) -> dict[str, Any]: ...
    def observe(self, job: dict[str, Any]) -> JobObservation: ...
    def report(self, job: dict[str, Any]) -> dict[str, Any]: ...
    def cancel(self, job: dict[str, Any]) -> dict[str, Any]: ...
    def recover(self, job: dict[str, Any]) -> dict[str, Any]: ...


class _Backend:
    """Translation to the shared observation contract, preserving raw v1 records."""

    def report(self, job):
        return self.check(job)

    def observe(self, job):
        return JobObservation.from_record(self.report(job), status_key="status")

    def recover(self, job):
        # Reattach by durable handle. Recover does not mean rerun.
        return self.report(job)


class LocalProcessRunner(_Backend):
    """Detached supervisor owns process lifetime; controllers own observations."""

    runner_name = "local_process"
    capabilities = BackendCapabilities(cancel=True, recover=True, claim=False)

    def submit(self, spec: dict[str, Any]) -> dict[str, Any]:
        job_dir = Path(spec["job_dir"]).resolve()
        job_dir.mkdir(parents=True, exist_ok=True)
        control = JobControl(job_dir)
        existing = control.load()
        job_id = spec.get("job_id") or (existing or {}).get("record", {}).get("job_id") or str(uuid4())
        job_spec = {**spec, "job_id": job_id, "job_dir": str(job_dir), "runner": self.runner_name}
        payload = job_spec.pop("payload")
        _timeout(job_spec)
        state, is_new = control.reserve(job_spec, payload, _status(job_id, "submitted", job_spec), implicit_id=not spec.get("job_id"))
        handle = {"job_id": state["record"]["job_id"], "job_dir": str(job_dir), "attempt_id": state["attempt_id"]}
        if is_new:
            try:
                # The supervisor uses the framework interpreter. The actual
                # worker remains in the requested plugin interpreter/env/cwd.
                cmd = [sys.executable, "-u", "-m", "core.plugins.job_runner", "supervise", str(job_dir), state["attempt_id"]]
                with (FileStore.stream(job_dir / "stdout.log", "a") as stdout,
                      FileStore.stream(job_dir / "stderr.log", "a") as stderr):
                    subprocess.Popen(
                        cmd, cwd=str(_ROOT), env=worker_env(), stdout=stdout,
                        stderr=stderr, stdin=subprocess.DEVNULL, text=True,
                        start_new_session=(os.name != "nt"),
                        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                    )
            except OSError as exc:
                control.finish(state["attempt_id"], "failed", f"Supervisor launch failed: {exc}")
        return self.check(handle)

    def check(self, job):
        control = JobControl(job["job_dir"])
        state = control.verify_handle(job)
        if state is None:
            return _read_durable_status(job)
        return control.observed(state)

    def cancel(self, job):
        control = JobControl(job["job_dir"])
        state = control.verify_handle(job)
        if state is None:
            record = _read_durable_status(job)
            if record["status"] in TERMINAL_STATUSES:
                return record
            raise UnsupportedControl("Legacy local job lacks verified supervisor identity")
        control.cancel(state["attempt_id"])
        return self.check(job)


def _timeout(spec):
    timeout = float(spec.get("timeout") or get_config().experiment_timeout_seconds)
    if not 0 < timeout < float("inf"):
        raise ValueError("Task timeout must be finite and positive")
    return timeout


def supervise_job(job_dir: str, attempt_id: str) -> None:
    """One claimed supervisor enforces timeout/cancel even after submitter exit."""
    root = Path(job_dir).resolve()
    control = JobControl(root)
    if not control.claim(attempt_id):
        return
    child = None
    reaped = False
    try:
        spec = _read_json(root / "job.json")
        if control.load()["cancel_requested"]:
            control.finish(attempt_id, "cancelled")
            return
        cmd = _worker_command(spec, root) + ["--attempt", attempt_id]
        env = os.environ.copy()
        env.update(spec.get("env") or {})
        env.setdefault("RESEARCH_LOG_CONFIG", _LOG_CONFIG_PATH)
        deadline = time.monotonic() + _timeout(spec)
        options = child_options()
        child = subprocess.Popen(cmd, cwd=str(_ROOT), env=child_environment(worker_env(env)), stdin=subprocess.DEVNULL, **options, **supervisor_parent_death_options())
        control.update(attempt_id, {"worker_spawned": True, "worker_group": child.pid if options["start_new_session"] else None})
        while not has_exited(child):
            state = control.load()
            phase = "cancelled" if state["cancel_requested"] else "timed_out" if time.monotonic() >= deadline else None
            if phase:
                stop_child(child)
                reaped = True
                reason = f"Task {spec.get('task_path')!r} timed out after {_timeout(spec):g} seconds" if phase == "timed_out" else "Cancellation confirmed by supervisor"
                control.finish(attempt_id, phase, reason)
                return
            time.sleep(0.05)

        returncode = reap_completed(child)
        reaped = True
        status_path = root / "worker-status.json"
        if status_path.exists():
            worker_status = _read_json(status_path)
            if returncode == 0 and worker_status.get("status") == "succeeded":
                control.finish(attempt_id, "succeeded", result=_read_json(root / "worker-result.json"))
                return
            if worker_status.get("status") == "failed":
                control.finish(attempt_id, "failed", worker_status.get("error"))
                return
        state = control.load()
        if state["cancel_requested"] and not state["worker_claimed"]:
            control.finish(attempt_id, "cancelled")
        else:
            control.finish(attempt_id, "failed", f"Worker exited {returncode} without a complete result; external effects not verified")
    except BaseException as exc:
        # Do not record terminal failure until the process is stopped. If
        # cleanup itself fails, ledger remains active/unknown on controller read.
        if child is not None and not reaped:
            stop_child(child)
        control.finish(attempt_id, "failed", f"Supervisor failed: {type(exc).__name__}: {exc}")
        raise


class RayRunner(_Backend):
    """Ray execution with actor-owned reservations and cooperative task control.

    The v2 actor is isolated from pre-upgrade detached actors. Existing v1
    jobs stay readable; control is explicitly unsupported for those handles.
    """

    runner_name = "ray"
    capabilities = BackendCapabilities(cancel=True, recover=True, claim=False,
                                       reason="Cancellation requires a v2 managed attempt and a reachable actor")

    def __init__(self) -> None:
        self._cfg = get_config()

    def submit(self, spec: dict[str, Any]) -> dict[str, Any]:
        job_dir = Path(spec["job_dir"]).resolve()
        job_dir.mkdir(parents=True, exist_ok=True)
        control = JobControl(job_dir)
        existing = control.load()
        job_id = spec.get("job_id") or (existing or {}).get("record", {}).get("job_id") or str(uuid4())
        job_spec = {**spec, "job_id": job_id, "job_dir": str(job_dir), "runner": self.runner_name,
                    "ray_namespace": getattr(self._cfg, "ray_namespace", None)}
        payload = job_spec.pop("payload")
        _timeout(job_spec)
        state, is_new = control.reserve(job_spec, payload, _status(job_id, "submitted", job_spec), implicit_id=not spec.get("job_id"))
        attempt = state["attempt_id"]
        handle = {"job_id": state["record"]["job_id"], "job_dir": str(job_dir), "attempt_id": attempt}
        if not is_new:
            return self.check(handle)
        try:
            ray = _ensure_ray(self._cfg)
            store = _get_or_create_job_store(ray, self._cfg, managed=True)
            managed = _supports_managed(ray, store)
            if not managed:
                # Compatibility with an old actor implementation. Do not
                # advertise cancellation for this handle or auto-retry it.
                store = _get_or_create_job_store(ray, self._cfg)
            actor_name = _job_store_actor_name(self._cfg, managed=managed)
            control.update(attempt, {"ray_managed": managed, "actor_name": actor_name,
                                     "ray_namespace": job_spec["ray_namespace"]})
            submitted = state["record"]
            if managed:
                if not _ray_get(ray, store.register_attempt.remote(attempt, submitted)):
                    raise RuntimeError("Ray actor rejected durable attempt")
                task = ray.remote(_ray_execute_managed).options(runtime_env=_ray_runtime_env(job_spec, self._cfg), max_retries=0)
                ref = task.remote(job_spec, payload, actor_name, attempt)
                # Nest the ref to prevent Ray from dereferencing a top-level
                # ObjectRef when attaching it to the persistent actor.
                _ray_get(ray, store.attach_attempt.remote(attempt, {"ref": ref}))
            else:
                _ray_get(ray, store.upsert.remote(job_id, submitted))
                task = ray.remote(_ray_execute_task).options(runtime_env=_ray_runtime_env(job_spec, self._cfg), max_retries=0)
                task.remote(job_spec, payload, actor_name)
        except Exception as exc:
            # Remote submission may have been accepted even if the response was
            # lost. Leave the reservation immutable and prohibit replay.
            control.update(attempt, {"dispatch_uncertain": f"Ray dispatch uncertain: {exc}; do not replay"})
            return {**state["record"], "status": "unknown", "error": f"Ray dispatch uncertain: {exc}; do not replay"}
        return self.check(handle)

    def _store(self, state):
        ray = _ensure_ray(self._cfg)
        if state is None:
            return ray, _get_existing_job_store(ray, self._cfg)
        if not state.get("actor_name"):
            return ray, None
        store = ray.get_actor(state["actor_name"], namespace=state.get("ray_namespace") or None)
        return ray, store

    def check(self, job: dict[str, Any]) -> dict[str, Any]:
        control = JobControl(job["job_dir"])
        state = control.verify_handle(job)
        status = state["record"] if state is not None else _read_durable_status(job)
        if state is not None and status["status"] in TERMINAL_STATUSES:
            return control.observed(state)
        try:
            ray, store = self._store(state)
            if store is None:
                raise RuntimeError("Ray actor unavailable")
            if state is not None and state.get("ray_managed"):
                remote = _ray_get(ray, store.inspect_attempt.remote(state["attempt_id"]))
            else:
                remote = _ray_get(ray, store.get.remote(str(status.get("job_id") or "")))
            if not isinstance(remote, dict) or not remote:
                raise RuntimeError("No attested remote record")
            if state is not None:
                if state.get("dispatch_uncertain") and remote.get("status") == "submitted":
                    remote = {**remote, "status": "unknown", "error": state["dispatch_uncertain"]}
                updated = control.sync_remote(state["attempt_id"], remote)
                return control.observed(updated, startup_grace=float("inf"))
            _sync_ray_status(Path(job["job_dir"]), remote)
            return _read_durable_status(job)
        except Exception as exc:
            # Historical records retain their v1 last-known status. A new
            # managed attempt without actor evidence must remain unknown.
            if state is None or status["status"] in TERMINAL_STATUSES:
                return status
            return {**status, "status": "unknown", "error": f"Ray observation unavailable: {exc}; do not replay"}

    def cancel(self, job):
        control = JobControl(job["job_dir"])
        state = control.verify_handle(job)
        status = self.check(job)
        if status["status"] in TERMINAL_STATUSES:
            return status
        if state is None or not state.get("ray_managed"):
            raise UnsupportedControl("Ray job lacks a v2 actor reservation; cancellation cannot be verified")
        try:
            ray, store = self._store(state)
            remote = _ray_get(ray, store.cancel_attempt.remote(state["attempt_id"]))
            if not isinstance(remote, dict) or not remote:
                raise RuntimeError("Actor has no matching attempt")
            control.sync_remote(state["attempt_id"], remote)
        except Exception as exc:
            raise UnsupportedControl(f"Could not verify Ray cancellation: {exc}") from exc
        return self.check(job)


def _ray_get(ray, value):
    # Older wrapper runtimes may not expose a timeout keyword. Re-reading the
    # same ObjectRef is safe and cannot re-execute the actor method.
    try:
        return ray.get(value, timeout=10)
    except TypeError:
        return ray.get(value)


def _supports_managed(ray, store):
    try:
        return _ray_get(ray, store.protocol.remote()) == "researcher/runner/2"
    except AttributeError:
        return False


def get_runner(name: str | None = None) -> JobRunner:
    runner = name or "local_process"
    if runner == "local_process":
        return LocalProcessRunner()
    if runner == "ray":
        return RayRunner()
    raise ValueError(f"Unknown job runner {runner!r}")


def _watch_supervisor(control: JobControl, attempt_id: str) -> bool:
    """Attest worker's own session and watch the supervisor's Linux identity.

    The worker may only signal its own verified group, never a persisted PID
    that might now belong to other work. Deliberately detached descendants
    and a stalled worker watchdog remain outside this guarantee.
    """
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        state = control.load()
        if (state is None or state["attempt_id"] != attempt_id
                or state["cancel_requested"] or process_alive(state.get("supervisor")) is False):
            return False
        if state.get("worker_spawned"):
            group = state.get("worker_group")
            if group is not None and (os.getpgrp() != group or os.getsid(0) != group):
                return False
            if group is not None and state.get("supervisor"):
                identity = state["supervisor"]

                def cleanup(*_args):
                    if os.getpgrp() == group and os.getsid(0) == group:
                        os.killpg(group, signal.SIGKILL)
                    os._exit(125)

                if hasattr(signal, "SIGUSR1"):
                    signal.signal(signal.SIGUSR1, cleanup)

                def watch():
                    while process_alive(identity) is not False:
                        time.sleep(0.2)
                    cleanup()

                threading.Thread(target=watch, daemon=True).start()
            return True
        time.sleep(0.05)
    return False


def run_job(job_dir: str, attempt_id: str | None = None) -> None:
    """Worker entry point. Runs one job and writes durable status/result files."""
    setup_logging(os.environ.get("RESEARCH_LOG_CONFIG") or _LOG_CONFIG_PATH)
    root = Path(job_dir).resolve()
    if not attempt_id and JobControl(root).load() is not None:
        raise ValueError("Managed job requires the matching claimed attempt; legacy worker invocation is fenced")
    if attempt_id:
        control = JobControl(root)
        if not _watch_supervisor(control, attempt_id) or not control.claim_worker(attempt_id):
            return
    status_path = root / ("worker-status.json" if attempt_id else "status.json")
    result_path = root / ("worker-result.json" if attempt_id else "result.json")
    spec = _read_json(root / "job.json")
    payload = _read_json(root / "payload.json")
    job_id = spec["job_id"]
    plugin_name = str(spec.get("plugin_name") or "")
    if plugin_name:
        setup_plugin_file_logging(
            plugin_name,
            logger_prefixes=[
                "core.plugins",
                "core.plugins.task_runner",
                "core.plugins.job_runner",
            ],
        )

    _write_json(status_path, _status(job_id, "running", spec))
    try:
        log.info("Running plugin job id=%s task=%s plugin=%s", job_id, spec.get("task_path"), plugin_name or "unknown")
        task = load_callable(spec["task_path"])
        if spec.get("cwd"):
            os.chdir(str(spec["cwd"]))
        result = task(payload)
        _write_json(result_path, result)
        _write_json(status_path, _status(job_id, "succeeded", spec))
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        with FileStore.stream(root / "stderr.log", "a", encoding="utf-8") as fh:
            fh.write(traceback.format_exc())
            fh.write("\n")
        _write_json(status_path, _status(job_id, "failed", spec, error=error))
        raise


def _ray_run_job(spec: dict[str, Any]) -> dict[str, Any]:
    job_dir = Path(spec["job_dir"]).resolve()
    cmd = _worker_command(spec, job_dir)
    env = os.environ.copy()
    env.update(spec.get("env") or {})
    stdout_path = job_dir / "stdout.log"
    stderr_path = job_dir / "stderr.log"

    try:
        with FileStore.stream(stdout_path, "a", encoding="utf-8") as stdout, FileStore.stream(stderr_path, "a", encoding="utf-8") as stderr:
            proc = subprocess.run(
                cmd,
                cwd=spec.get("cwd") or None,
                env=worker_env(env),
                stdout=stdout,
                stderr=stderr,
                stdin=subprocess.DEVNULL,
                text=True,
                check=False,
            )
    except Exception as exc:
        failed = _status(spec["job_id"], "failed", spec, error=f"{type(exc).__name__}: {exc}")
        _write_json(job_dir / "status.json", failed)
        return failed

    return {
        "job_id": spec["job_id"],
        "job_dir": str(job_dir),
        "returncode": proc.returncode,
    }


class _ResearchJobStore:
    def __init__(self) -> None:
        self._records: dict[str, dict[str, Any]] = {}
        self._attempts: dict[str, dict[str, Any]] = {}
        self._refs: dict[str, Any] = {}
        self._registered: dict[str, float] = {}

    # v1 compatibility path for previously deployed actors/workers.
    def upsert(self, job_id: str, record: dict[str, Any]) -> bool:
        self._records[str(job_id)] = dict(record)
        return True

    def get(self, job_id: str) -> dict[str, Any] | None:
        record = self._records.get(str(job_id))
        return dict(record) if isinstance(record, dict) else None

    def protocol(self):
        return "researcher/runner/2"

    def register_attempt(self, attempt, record):
        if attempt in self._attempts:
            return False
        self._attempts[attempt] = {**record, "runner_revision": 0}
        self._registered[attempt] = time.monotonic()
        return True

    def attach_attempt(self, attempt, boxed_ref):
        if attempt not in self._attempts:
            return False
        if self._attempts[attempt]["status"] not in TERMINAL_STATUSES:
            self._refs[attempt] = boxed_ref["ref"]
        return True

    def claim_attempt(self, attempt):
        record = self._attempts.get(attempt)
        if record is None or record["status"] != "submitted":
            return False
        record.update(status="running", updated_at=datetime.now(UTC).isoformat(), runner_revision=record["runner_revision"] + 1)
        return True

    def cancelled(self, attempt):
        record = self._attempts.get(attempt)
        if record is None:
            raise RuntimeError("Actor lost reservation")
        return record["status"] in {"cancelling", "cancelled"}

    def cancel_attempt(self, attempt):
        record = self._attempts.get(attempt)
        if record is None:
            return None
        if record["status"] == "submitted":
            # Claim is actor-atomic, so queued cancellation cannot start work.
            record.update(status="cancelled", updated_at=datetime.now(UTC).isoformat(), runner_revision=record["runner_revision"] + 1)
            self._refs.pop(attempt, None)
        elif record["status"] == "running":
            record.update(status="cancelling", updated_at=datetime.now(UTC).isoformat(), runner_revision=record["runner_revision"] + 1)
        return dict(record)

    def finish_attempt(self, attempt, phase, error=None, result=None):
        record = self._attempts.get(attempt)
        if record is None:
            raise RuntimeError("Actor lost reservation before accepting outcome")
        if record["status"] in {"running", "cancelling"}:
            if phase not in TERMINAL_STATUSES:
                raise ValueError("Outcome must be terminal")
            record.update(status=phase, error=error, updated_at=datetime.now(UTC).isoformat(), runner_revision=record["runner_revision"] + 1)
            if phase == "succeeded":
                record["result"] = result
            self._refs.pop(attempt, None)
        return dict(record)

    def inspect_attempt(self, attempt):
        record = self._attempts.get(attempt)
        if record is None:
            return None
        ref = self._refs.get(attempt)
        if ref is None and record["status"] not in TERMINAL_STATUSES and time.monotonic() - self._registered[attempt] > 5:
            return {**record, "status": "unknown", "error": "No attached Ray task reference; execution not verified; do not replay"}
        if ref is not None and record["status"] not in TERMINAL_STATUSES:
            # A ready task without an accepted terminal record has lost its
            # worker or actor response. Never resubmit based on such evidence.
            ray = importlib.import_module("ray")
            ready, _ = ray.wait([ref], timeout=0)
            if ready:
                record.update(status="unknown", error="Ray worker ended without accepted outcome; external effects unknown", runner_revision=record["runner_revision"] + 1)
                self._refs.pop(attempt, None)
        return dict(record)


def _ray_execute_managed(spec, payload, actor_name, attempt):
    ray = importlib.import_module("ray")
    actor = ray.get_actor(actor_name, namespace=spec.get("ray_namespace") or None)
    if not _ray_get(ray, actor.claim_attempt.remote(attempt)):
        return _ray_get(ray, actor.inspect_attempt.remote(attempt))
    result = None
    try:
        result = call_external_task(
            str(spec["task_path"]), dict(payload or {}),
            python=str(spec.get("python") or sys.executable), timeout=_timeout(spec),
            plugin_name=str(spec.get("plugin_name") or "framework"),
            logger_prefixes=list(spec.get("logger_prefixes") or []), cwd=spec.get("cwd"),
            pythonpath_entries=[str(_ROOT), *list(spec.get("pythonpath_entries") or [])],
            env_overrides=dict(spec.get("env") or {}), log=log,
            cancel_requested=lambda: _ray_get(ray, actor.cancelled.remote(attempt)),
        )
        phase = "succeeded"
        error = None
    except TaskCancelled as exc:
        phase = "cancelled"
        error = str(exc)
    except TaskTimeout as exc:
        phase = "timed_out"
        error = str(exc)
    except Exception as exc:
        phase = "failed"
        error = f"{type(exc).__name__}: {exc}"
    return _ray_get(ray, actor.finish_attempt.remote(attempt, phase, error, result))


def _ray_execute_task(spec: dict[str, Any], payload: dict[str, Any], actor_name: str) -> dict[str, Any]:
    ray = importlib.import_module("ray")
    actor = ray.get_actor(actor_name, namespace=spec.get("ray_namespace") or None)
    running = _status(spec["job_id"], "running", spec)
    ray.get(actor.upsert.remote(spec["job_id"], running))
    try:
        repo_root = str(Path(__file__).resolve().parents[2])
        result = call_external_task(
            str(spec["task_path"]),
            dict(payload or {}),
            python=str(spec.get("python") or sys.executable),
            timeout=int(spec.get("timeout") or get_config().experiment_timeout_seconds),
            plugin_name=str(spec.get("plugin_name") or "framework"),
            logger_prefixes=list(spec.get("logger_prefixes") or []),
            cwd=spec.get("cwd"),
            pythonpath_entries=[repo_root, *list(spec.get("pythonpath_entries") or [])],
            env_overrides=dict(spec.get("env") or {}),
            log=log,
        )
        succeeded = _status(spec["job_id"], "succeeded", spec)
        succeeded["result"] = result
        ray.get(actor.upsert.remote(spec["job_id"], succeeded))
        return succeeded
    except Exception as exc:
        failed = _status(spec["job_id"], "failed", spec, error=f"{type(exc).__name__}: {exc}")
        ray.get(actor.upsert.remote(spec["job_id"], failed))
        return failed


def _worker_command(spec: dict[str, Any], job_dir: Path) -> list[str]:
    python = spec.get("python") or sys.executable
    parts = command_parts(python)
    # When using `uv run` and the spec carries a plugin cwd, pin the project so the
    # correct venv is used regardless of the subprocess cwd (which is _ROOT).
    if len(parts) >= 2 and parts[0] == "uv" and parts[1] == "run" and spec.get("cwd"):
        parts = ["uv", "run", "--project", str(spec["cwd"])] + parts[2:]
    return parts + ["-u", "-m", "core.plugins.job_runner", "run", str(job_dir)]


def _read_durable_status(job: dict[str, Any]) -> dict[str, Any]:
    job_dir = Path(job["job_dir"])
    status_path = job_dir / "status.json"
    if not status_path.exists():
        return {
            **job,
            "status": "unknown",
            "error": f"Missing status file: {status_path}",
        }
    status = _read_json(status_path)
    result_path = job_dir / "result.json"
    if result_path.exists():
        status["result_path"] = str(result_path)
    status["stdout_path"] = str(job_dir / "stdout.log")
    status["stderr_path"] = str(job_dir / "stderr.log")
    return status


def _sync_ray_status(job_dir: Path, remote_status: dict[str, Any]) -> None:
    if remote_status.get("status") == "succeeded" and "result" in remote_status:
        _write_json(job_dir / "result.json", remote_status["result"])
    _write_json(job_dir / "status.json", remote_status)


def _job_store_actor_name(cfg: Any, *, managed=False) -> str:
    namespace = str(getattr(cfg, "ray_namespace", "") or "").strip()
    return f"{_JOB_STORE_ACTOR_NAME}::{namespace or 'default'}" + ("::v2" if managed else "")


def _get_existing_job_store(ray: Any, cfg: Any, *, managed=False) -> Any | None:
    try:
        return ray.get_actor(
            _job_store_actor_name(cfg, managed=managed),
            namespace=getattr(cfg, "ray_namespace", None) or None,
        )
    except Exception:
        return None


def _get_or_create_job_store(ray: Any, cfg: Any, *, managed=False) -> Any:
    actor = _get_existing_job_store(ray, cfg, managed=managed)
    if actor is not None:
        return actor
    actor_cls = ray.remote(_ResearchJobStore)
    try:
        return actor_cls.options(
            name=_job_store_actor_name(cfg, managed=managed),
            namespace=getattr(cfg, "ray_namespace", None) or None,
            lifetime="detached",
        ).remote()
    except Exception:
        # Another submitter may have won named actor creation. Reattach.
        actor = _get_existing_job_store(ray, cfg, managed=managed)
        if actor is None:
            raise
        return actor


def _ensure_ray(cfg: Any) -> Any:
    ray = importlib.import_module("ray")
    if ray.is_initialized():
        log.info(
            "job_runner | Using existing Ray runtime mode=%s address=%s namespace=%s dashboard=%s",
            getattr(cfg, "ray_mode", "local"),
            getattr(cfg, "ray_address", "auto") or "auto",
            getattr(cfg, "ray_namespace", None) or "-",
            _ray_dashboard_url(ray) or "unavailable",
        )
        return ray

    init_kwargs: dict[str, Any] = {"ignore_reinit_error": True}
    if getattr(cfg, "ray_namespace", None):
        init_kwargs["namespace"] = cfg.ray_namespace
    if getattr(cfg, "ray_mode", "local") == "remote":
        init_kwargs["address"] = getattr(cfg, "ray_address", "auto") or "auto"

    ray.init(**init_kwargs)
    log.info(
        "job_runner | Ray initialized mode=%s address=%s namespace=%s dashboard=%s",
        getattr(cfg, "ray_mode", "local"),
        init_kwargs.get("address", "local"),
        init_kwargs.get("namespace", "-"),
        _ray_dashboard_url(ray) or "unavailable",
    )
    return ray


def _ray_dashboard_url(ray: Any) -> str:
    candidates: list[Any] = []
    try:
        runtime_context = getattr(ray, "get_runtime_context", None)
        if callable(runtime_context):
            candidates.append(runtime_context())
    except Exception:
        pass
    try:
        worker = getattr(getattr(ray, "_private", None), "worker", None)
        candidates.append(getattr(worker, "global_worker", None))
    except Exception:
        pass

    for candidate in candidates:
        for attr in ("dashboard_url", "webui_url"):
            value = getattr(candidate, attr, None)
            if isinstance(value, str) and value.strip():
                return value.strip()
        node = getattr(candidate, "node", None)
        for attr in ("webui_url", "dashboard_url"):
            value = getattr(node, attr, None)
            if isinstance(value, str) and value.strip():
                return value.strip()
        address_info = getattr(node, "address_info", None)
        if isinstance(address_info, dict):
            for key in ("webui_url", "dashboard_url"):
                value = address_info.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
    return ""


def _ray_runtime_env(spec: dict[str, Any], cfg: Any) -> dict[str, Any]:
    runtime_env: dict[str, Any] = {}
    env = worker_env(spec.get("env") or {})
    if env:
        env_vars = {str(k): str(v) for k, v in env.items() if v is not None}
        if getattr(cfg, "ray_mode", "local") != "local":
            env_vars.pop("PYTHONPATH", None)
        if env_vars:
            runtime_env["env_vars"] = env_vars
    if getattr(cfg, "ray_mode", "local") != "local":
        runtime_env["working_dir"] = str(Path(__file__).resolve().parents[2])
    return runtime_env


def _status(
    job_id: str,
    status: str,
    spec: dict[str, Any],
    error: str | None = None,
) -> dict[str, Any]:
    now = datetime.now(UTC).isoformat()
    return {
        "job_id": job_id,
        "job_dir": spec["job_dir"],
        "runner": spec.get("runner", "local_process"),
        "task_path": spec.get("task_path"),
        "status": status,
        "stage": spec.get("stage"),
        "proposal_name": spec.get("proposal_name"),
        "artifact_id": spec.get("artifact_id"),
        "experiment_id": spec.get("experiment_id"),
        "submitted_at": spec.get("submitted_at") or now,
        "updated_at": now,
        "result_path": str(Path(spec["job_dir"]) / "result.json"),
        "stdout_path": str(Path(spec["job_dir"]) / "stdout.log"),
        "stderr_path": str(Path(spec["job_dir"]) / "stderr.log"),
        "error": error,
    }


def _read_json(path: Path) -> Any:
    return FileStore.load(path)


def _write_json(path: Path, value: Any) -> None:
    FileStore.snapshot(path, value)


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    run_parser = sub.add_parser("run")
    run_parser.add_argument("job_dir")
    run_parser.add_argument("--attempt")
    supervisor = sub.add_parser("supervise")
    supervisor.add_argument("job_dir")
    supervisor.add_argument("attempt_id")
    args = parser.parse_args()

    if args.cmd == "run":
        run_job(args.job_dir, args.attempt)
    elif args.cmd == "supervise":
        supervise_job(args.job_dir, args.attempt_id)


if __name__ == "__main__":
    main()
