"""Keep Python worker pipes and redirected logs UTF-8 even with legacy parents."""
import os
import sys
from pathlib import Path


def command_parts(command):
    """Keep executable paths containing spaces intact, including Python -m runners."""
    value = str(command).strip()
    executable, marker, args = value.partition(" -m ")
    if Path(executable).is_file():
        return [executable] + (["-m", *args.split()] if marker else [])
    return value.split()


def configure_output():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")


def worker_env(env=None):
    from researcher.events import environment
    return {**(os.environ if env is None else env), "PYTHONIOENCODING": "utf-8:backslashreplace", **environment()}
