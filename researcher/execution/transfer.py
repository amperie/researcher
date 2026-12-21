"""Stage read-only result copies locally before exposing them to publication."""
import os
from researcher.storage import FileStore
from pathlib import Path
import subprocess
import tempfile


def retrieve(host,relative,target,patterns):
    target.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        for pattern in patterns:
            if Path(pattern).anchor or ".." in Path(pattern).parts:
                raise ValueError("Result patterns must be relative to the run directory")
            dest=Path(temp)/Path(pattern).parent
            dest.mkdir(parents=True,exist_ok=True)
            src=f"{host['ssh']}:{host['cwd']}/{relative}/{pattern}"
            subprocess.run(['scp','-q','-o','BatchMode=yes','-o','ConnectTimeout=8',
                            '-i',os.path.expanduser(host['identity']),src,str(dest)],check=True,timeout=240)
        for f in FileStore.match(temp, '**/*'):
            if f.is_file():
                final=target/f.relative_to(temp)
                final.parent.mkdir(parents=True,exist_ok=True)
                f.replace(final)
