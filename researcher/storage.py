"""Local path routing shared by the SDK and the explorer."""
import json
from pathlib import Path


def runtime_path(value):
    """Relocate configured runtime directories without changing campaign identity."""
    config = Path.home() / ".config" / "researcher" / "storage.json"
    path = Path(value).expanduser()
    if not config.is_file():
        return path
    resolved = path.resolve()
    mapping = FileStore.load(config)
    for source, target in mapping.items():
        src, dst = Path(source), Path(target)
        if not src.is_absolute() or not dst.is_absolute():
            raise ValueError("Runtime storage mappings must use absolute paths")
        if resolved.is_relative_to(src):
            return dst / resolved.relative_to(src)
    return path


class FileStore:
    """Local files, shared runtime evidence and logs."""

    @staticmethod
    def text(path, encoding="utf-8", errors=None):
        return Path(path).read_text(encoding=encoding, errors=errors)

    @staticmethod
    def load(path):
        return json.loads(FileStore.text(path, encoding="utf-8-sig"))

    @staticmethod
    def resource_json(resource):
        """Read an installed package resource, including zipped distributions."""
        return json.loads(resource.read_text(encoding="utf-8"))

    @staticmethod
    def binary(path):
        return Path(path).read_bytes()

    @staticmethod
    def write(path, data, encoding="utf-8"):
        return Path(path).write_text(data, encoding=encoding)

    @staticmethod
    def snapshot(path, payload):
        from uuid import uuid4
        tmp = path.with_suffix(f".{uuid4().hex}.tmp")
        try:
            FileStore.write(tmp, json.dumps(payload, ensure_ascii=False, default=str))
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)

    @staticmethod
    def link(source, target):
        """Atomically expose a completed file without overwriting an existing path."""
        import os
        os.link(source, target)

    @staticmethod
    def append_result(folder, result):
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / "results.jsonl").open("a", encoding="utf8") as stream:
            import os
            print(json.dumps(result, default=str), file=stream)
            stream.flush()
            os.fsync(stream.fileno())

    @staticmethod
    def tail(path, size=8192):
        with path.open("rb") as stream:
            stream.seek(max(0, stream.seek(0, 2) - size))
            return stream.read(size).decode("utf8", "replace")

    @staticmethod
    def match(folder, pattern):
        return Path(folder).glob(pattern)

    @staticmethod
    def stream(path, *args, **kwargs):
        return Path(path).open(*args, **kwargs)

    @staticmethod
    def service_token(folder):
        import os
        import secrets
        path = folder / "token"
        if not path.exists():
            with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as stream:
                stream.write(secrets.token_urlsafe(48))
        return FileStore.text(path).strip()
