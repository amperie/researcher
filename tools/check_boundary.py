"""Check staged files against a repository-specific external policy."""
import hashlib
import os
import re
import subprocess
import sys
from pathlib import PurePosixPath


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check(path, data, policy, approved):
    p = PurePosixPath(path.lower())
    if (set(p.parts) & {"dev", "mlruns", "logs", ".venv", "__pycache__"}
            or p.name == ".env" or re.search(r"\.(db|sqlite3?)(-.*)?$|\.(log|pt|pth|safetensors|npz|pkl|zip)$", p.name)):
        return "runtime artifact"
    if b"\0" in data or not valid_text(data):
        if digest(data) not in approved:
            return "unreviewed binary"
        data = b""
    normalized = re.sub(rb"[^a-z0-9]", b"", (path.encode() + b"\n" + data).lower())
    for size, hashes in policy.items():
        if any(digest(normalized[i:i+size]) in hashes for i in range(len(normalized)-size+1)):
            return "restricted identifier"
    return None


def valid_text(data):
    try:
        data.decode()
        return True
    except UnicodeDecodeError:
        return False


def main():
    policy = {}
    for item in os.environ.get("PRIVATE_IDENTIFIER_HASHES", "").split():
        if not re.fullmatch(r"[1-9]\d*:[a-f0-9]{64}", item):
            sys.exit("Invalid identifier policy")
        size, value = item.split(":")
        policy.setdefault(int(size), set()).add(value)
    if not policy:
        sys.exit("Missing PRIVATE_IDENTIFIER_HASHES")
    approved = set(os.environ.get("APPROVED_BINARY_HASHES", "").split())
    entries = subprocess.check_output(["git", "ls-files", "--stage", "-z"])
    failed = False
    with subprocess.Popen(["git", "cat-file", "--batch"], stdin=-1, stdout=-1) as git:
        for index, entry in enumerate(entries.split(b"\0")[:-1], 1):
            meta, path = entry.split(b"\t", 1)
            mode, oid, stage = meta.split()
            if stage != b"0" or not mode.startswith(b"100"):
                sys.exit("Unsupported index entry")
            git.stdin.write(oid + b"\n")
            git.stdin.flush()
            _, kind, length = git.stdout.readline().split()
            data = git.stdout.read(int(length))
            if kind != b"blob" or git.stdout.read(1) != b"\n":
                sys.exit("Invalid Git object")
            reason = check(path.decode(), data, policy, approved)
            if reason:
                print(f"Index entry {index} rejected ({reason})")
                failed = True
        git.stdin.close()
        return int(failed or git.wait())


if __name__ == "__main__":
    sys.exit(main())
