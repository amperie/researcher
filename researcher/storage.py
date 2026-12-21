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
    mapping = json.loads(config.read_text(encoding="utf-8-sig"))
    for source, target in mapping.items():
        src, dst = Path(source), Path(target)
        if not src.is_absolute() or not dst.is_absolute():
            raise ValueError("Runtime storage mappings must use absolute paths")
        if resolved.is_relative_to(src):
            return dst / resolved.relative_to(src)
    return path
