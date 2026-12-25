"""Process ownership primitives used by the graph worker supervisor and bridge."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

from researcher._provider_process import MANAGED_GROUP_ENV


# Only an owning parent may signal a group. waitid(..., WNOWAIT) observes exit
# without releasing the child PID, preventing process-group ID reuse between
# observation and group termination. Non-POSIX platforms retain child-only
# termination rather than guessing descendant identities.
_GROUP_TERMINATION = os.name == "posix" and all(
    hasattr(os, key) for key in ("waitid", "P_PID", "WEXITED", "WNOHANG", "WNOWAIT")
)


def child_options():
    return {"start_new_session": _GROUP_TERMINATION}


def child_environment(env):
    """Tell nested opt-in SDK calls to stay in this supervisor's group."""
    return {**env, **({MANAGED_GROUP_ENV: "1"} if _GROUP_TERMINATION else {})}


def has_exited(process):
    if _GROUP_TERMINATION:
        return os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
    return process.poll() is not None


def stop_child(process, *, grace=0.2):
    """Stop and reap our own still-unreaped child, including its POSIX group.

    Never call this on a process reconstructed from persisted PID data. Caller
    must not have waited/polled the POSIX child or handed ownership elsewhere.
    """
    if _GROUP_TERMINATION and isinstance(process.pid, int) and process.pid > 0:
        # ProcessLookupError can mean all group members have exited. Child PID
        # remains reserved until wait(), so neither signal risks PID reuse.
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(process.pid, sig)
            except ProcessLookupError:
                pass
            if sig == signal.SIGTERM:
                time.sleep(grace)
    else:
        process.kill()
    return process.wait(timeout=5)


def owns_group(process):
    return _GROUP_TERMINATION and isinstance(process.pid, int) and process.pid > 0


def reap_completed(process):
    """Reap an already-exited leader after removing leftover owned children."""
    if owns_group(process):
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    return process.wait(timeout=5)


def supervisor_parent_death_options():
    """Linux direct-launch contract; must only run before any launcher threads."""
    if not sys.platform.startswith("linux"):
        return {}
    import ctypes
    parent = os.getpid()
    libc = ctypes.CDLL(None, use_errno=True)

    def on_fork():
        # The worker installs SIGUSR1 group cleanup once its session is
        # attested; before then the default signal stops the direct child.
        if libc.prctl(1, signal.SIGUSR1, 0, 0, 0) != 0 or os.getppid() != parent:
            os._exit(125)

    return {"preexec_fn": on_fork}
