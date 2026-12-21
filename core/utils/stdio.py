"""Keep Python worker pipes and redirected logs UTF-8 even with legacy parents."""
import os
import sys


def configure_output():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")


def worker_env(env=None):
    return {**(os.environ if env is None else env), "PYTHONIOENCODING": "utf-8:backslashreplace"}
