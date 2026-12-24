"""Own one synchronous v1 provider invocation without leaking its process group.

The wire protocol is UTF-8 stdin to EOF, one JSON stdout and stderr logs.
On POSIX with waitid(WNOWAIT), the leader remains unreaped until its owned
group is stopped. Private anonymous file captures avoid waiting for EOF on
pipes inherited by a lingering descendant. They do not create persistent
provider artifacts. A process that deliberately leaves its session/group is
outside this ownership contract.
"""
from __future__ import annotations

import os
import signal
import subprocess
import tempfile
import time


MANAGED_GROUP_ENV = "RESEARCHER_MANAGED_PROCESS_GROUP"


_GROUP_WAIT = os.name == "posix" and all(
    hasattr(os, name) for name in ("waitid", "P_PID", "WEXITED", "WNOHANG", "WNOWAIT", "killpg", "pread")
)


def _exited(process):
    # Do not call process.poll()/wait() before signalling the owned group:
    # either would reap an exited leader and permit its PID to be reused.
    return os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None


def _stop_owned_group(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass  # Every member already exited.


def _captured(stream):
    """Read exactly the available capture without changing shared file offset."""
    remaining = os.fstat(stream.fileno()).st_size
    chunks = []
    offset = 0
    while remaining:
        chunk = os.pread(stream.fileno(), min(remaining, 1024 * 1024), offset)
        if not chunk:
            break
        chunks.append(chunk)
        offset += len(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _text(data):
    # subprocess.run(encoding="utf-8") applies universal newline translation
    # and raises UnicodeError even for malformed stderr; retain that behavior.
    return data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


def run_provider(command, *, cwd, request, timeout, env):
    if not _GROUP_WAIT or env.get(MANAGED_GROUP_ENV) == "1":
        # Preserve same-group invocation inside an outer queue/graph/SDK
        # supervisor; a nested new session would escape outer cancellation.
        # Without WNOWAIT, fall back to the legacy child-only contract.
        return subprocess.run(command, cwd=cwd, input=request, capture_output=True,
                              encoding="utf-8", timeout=timeout, env=env)

    with tempfile.TemporaryFile() as stdin, tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        stdin.write(request.encode("utf-8"))
        stdin.flush()
        stdin.seek(0)
        process = subprocess.Popen(command, cwd=cwd, stdin=stdin, stdout=stdout, stderr=stderr,
                                   start_new_session=True, env={**env, MANAGED_GROUP_ENV: "1"})
        deadline = time.monotonic() + timeout
        try:
            while True:
                if _exited(process):
                    # Leader status is fixed; remove remaining owned group
                    # members before reaping it. A killed descendant must not
                    # turn the leader's successful JSON response into a failure.
                    _stop_owned_group(process)
                    code = process.wait()
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(command, timeout)
                time.sleep(min(.02, remaining))
        except BaseException as exc:
            # Cancellation, deadline and application interrupts never imply a
            # safe replay: only stop our still-owned process group.
            if process.returncode is None:
                try:
                    _exited(process)  # ensure the leader is still our child
                except (ChildProcessError, OSError):
                    # An external application reaper took ownership; cannot
                    # signal this numeric group safely anymore.
                    exc.add_note("Provider process ownership lost; group termination not verified")
                else:
                    try:
                        _stop_owned_group(process)
                        process.wait(timeout=5)
                    except (OSError, subprocess.TimeoutExpired):
                        exc.add_note("Provider process-group termination not verified")
            if isinstance(exc, subprocess.TimeoutExpired):
                # subprocess.communicate timeout diagnostics are explicitly
                # bytes, even when the normal response is decoded as text.
                try:
                    exc.output = _captured(stdout) or None
                    exc.stderr = _captured(stderr) or None
                except OSError:
                    exc.add_note("Partial provider output could not be read")
            raise
        return subprocess.CompletedProcess(command, code, _text(_captured(stdout)), _text(_captured(stderr)))
