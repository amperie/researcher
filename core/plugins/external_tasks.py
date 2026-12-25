"""Shared subprocess bridge for plugin task execution.

Adapters provide the task path, payload, interpreter, cwd, and any extra
PYTHONPATH/env requirements. This module owns the generic mechanics of invoking
``core.plugins.task_runner`` and decoding its JSON response.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from core.utils.stdio import command_parts, worker_env
import subprocess
import threading
import time
from typing import Any, Callable

from core.plugins.managed_process import child_options, child_environment, stop_child, owns_group, has_exited, reap_completed

from core.utils import terminal_progress


def _default_log_config_path() -> str:
    return str((Path(__file__).resolve().parents[2] / "configs" / "config.yaml").resolve())


def build_pythonpath(
    entries: list[str | os.PathLike[str]],
    *,
    existing_pythonpath: str = "",
) -> str:
    values: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        value = str(Path(entry).resolve())
        if value and value not in seen:
            values.append(value)
            seen.add(value)
    if existing_pythonpath:
        for value in existing_pythonpath.split(os.pathsep):
            stripped = value.strip()
            if stripped and stripped not in seen:
                values.append(stripped)
                seen.add(stripped)
    return os.pathsep.join(values)


class TaskCancelled(RuntimeError):
    """The owning bridge confirmed task-process termination after cancellation."""


class TaskTimeout(RuntimeError):
    """The owning bridge terminated a task after its deadline."""


def call_external_task(
    task_path: str,
    payload: dict[str, Any],
    *,
    python: str,
    timeout: int,
    plugin_name: str,
    logger_prefixes: list[str],
    cwd: str | None = None,
    pythonpath_entries: list[str | os.PathLike[str]] | None = None,
    env_overrides: dict[str, str] | None = None,
    log=None,
    cancel_requested: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    env = os.environ.copy()
    # A different interpreter must locate its own standard library.
    env.pop("PYTHONHOME", None)
    pythonpath = build_pythonpath(
        list(pythonpath_entries or []),
        existing_pythonpath=env.get("PYTHONPATH", ""),
    )
    if pythonpath:
        env["PYTHONPATH"] = pythonpath
    env["RESEARCH_PLUGIN_LOG"] = plugin_name
    env["RESEARCH_PLUGIN_LOGGERS"] = ",".join(logger_prefixes)
    env.setdefault("RESEARCH_LOG_CONFIG", _default_log_config_path())
    env.setdefault("PYTHONUTF8", "1")
    for key, value in (env_overrides or {}).items():
        env[str(key)] = str(value)

    cmd = command_parts(python) + ["-u", "-m", "core.plugins.task_runner", task_path]
    if not 0 < float(timeout) < float("inf"):
        raise ValueError("Task timeout must be finite and positive")
    deadline = time.monotonic() + timeout
    payload_json = json.dumps(payload, default=str)
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=child_environment(worker_env(env)),
        cwd=cwd,
        **child_options(),
    )

    stdout_chunks: list[str] = []
    stderr_chunks: list[str] = []

    def _read_stdout() -> None:
        if not proc.stdout:
            return
        for line in iter(proc.stdout.readline, ""):
            stdout_chunks.append(line)
            stripped = line.rstrip("\n")
            if terminal_progress.handle_progress_line(stripped):
                continue
            if stripped and log is not None and not _looks_like_json_line(stripped):
                log.info("[%s bridge] %s", plugin_name, stripped)

    def _relay_stderr() -> None:
        if not proc.stderr:
            return
        for line in iter(proc.stderr.readline, ""):
            stripped = line.rstrip("\n")
            stderr_chunks.append(line)
            if terminal_progress.handle_progress_line(stripped):
                continue
            if stripped and log is not None:
                log.info("[%s bridge] %s", plugin_name, stripped)

    t_out = threading.Thread(target=_read_stdout, daemon=True)
    t_err = threading.Thread(target=_relay_stderr, daemon=True)
    t_out.start()
    t_err.start()

    def _write_payload() -> None:
        if proc.stdin:
            try:
                proc.stdin.write(payload_json)
            except (BrokenPipeError, OSError):
                pass
            finally:
                try:
                    proc.stdin.close()
                except OSError:
                    pass

    # A provider that does not read its input cannot block the caller past
    # the timeout. The owner still kills/reaps it and releases the pipe.
    writer = threading.Thread(target=_write_payload, daemon=True)
    writer.start()
    reaped = False
    stopping = False
    try:
        if owns_group(proc):
            while not has_exited(proc):
                if time.monotonic() >= deadline:
                    stopping = True
                    stop_child(proc)
                    raise TaskTimeout(f"Task {task_path!r} timed out after {timeout} seconds")
                if cancel_requested is not None and cancel_requested():
                    stopping = True
                    stop_child(proc)
                    raise TaskCancelled(f"Task {task_path!r} cancelled")
                time.sleep(0.05 if cancel_requested is not None else 0.02)
            reap_completed(proc)
            reaped = True
        else:
            while True:
                remaining = max(0, deadline - time.monotonic())
                try:
                    proc.wait(timeout=min(remaining, 0.1) if cancel_requested is not None else remaining)
                    reaped = True
                    break
                except subprocess.TimeoutExpired as exc:
                    if cancel_requested is None or time.monotonic() >= deadline:
                        stopping = True
                        stop_child(proc)
                        raise TaskTimeout(f"Task {task_path!r} timed out after {timeout} seconds") from exc
                    if cancel_requested():
                        stopping = True
                        stop_child(proc)
                        raise TaskCancelled(f"Task {task_path!r} cancelled")
    finally:
        if not reaped and not stopping:
            stop_child(proc)
        writer.join(timeout=2)
        t_out.join(timeout=2)
        t_err.join(timeout=2)

    stdout_data = "".join(stdout_chunks)
    stderr_data = "".join(stderr_chunks)
    if proc.returncode != 0:
        json_error = _extract_json_error(stdout_data)
        detail = json_error or _tail_text(stdout_data, limit=1200) or _tail_text(stderr_data, limit=1200)
        raise RuntimeError(f"Task {task_path!r} exited {proc.returncode}: {detail}")

    json_line = next(
        (line for line in reversed(stdout_data.splitlines()) if line.lstrip().startswith(("{", "["))),
        None,
    )
    if json_line is None:
        raise RuntimeError(f"Task {task_path!r} produced no JSON output")

    result = json.loads(json_line)
    if isinstance(result, dict) and "error" in result:
        raise RuntimeError(f"Task {task_path!r} error: {result['error']}")
    return result


def _extract_json_error(stdout_data: str) -> str:
    for line in reversed(stdout_data.splitlines()):
        stripped = line.strip()
        if not stripped.startswith("{"):
            continue
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict) and payload.get("error"):
            return str(payload["error"])
    return ""


def _tail_text(value: str, *, limit: int) -> str:
    text = value.strip()
    if not text:
        return ""
    if len(text) <= limit:
        return text
    return text[-limit:]


def _looks_like_json_line(value: str) -> bool:
    stripped = value.strip()
    return stripped.startswith(("{", "[")) and stripped.endswith(("}", "]"))
