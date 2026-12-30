"""Bounded, process-local, incrementally refreshed workspace history index.

The files remain authoritative: no persistent index, migration, or cache-only
data. Metadata checks avoid re-parsing unchanged snapshots; malformed stable
files are negatively cached, while transient reads are retried next query.
"""
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from hashlib import file_digest
import os
from threading import RLock
from typing import Any



def _signature(path):
    if os.name == "nt":
        with open(path, "rb") as handle:
            stat = os.fstat(handle.fileno())
            # Same-length rewrites can share both Windows timestamps within one clock tick.
            return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns,
                    stat.st_ctime_ns, file_digest(handle, "sha256").digest())
    else:
        stat = os.stat(path)
    # Include inode/device for atomic replacements and ctime for in-place
    # updates even when a writer restores the original mtime.
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _history_files(source):
    """Enumerate the same profile/history/*.json tree in path-part order.

    scandir avoids creating and sorting thousands of transient Path objects
    for warm lookups. One live stat per discovered file remains necessary.
    """
    try:
        with os.scandir(source) as entries:
            profiles = sorted((entry for entry in entries if entry.is_dir()), key=lambda entry: entry.name)
    except (FileNotFoundError, NotADirectoryError, PermissionError):
        return
    for profile in profiles:
        try:
            with os.scandir(os.path.join(profile.path, "history")) as entries:
                names = sorted(entry.path for entry in entries if entry.name.endswith(".json"))
        except (FileNotFoundError, NotADirectoryError, PermissionError):
            continue
        yield from names


def _copy_json(value):
    """Detach mutable JSON containers without serializing or re-parsing."""
    if isinstance(value, dict):
        return {key: _copy_json(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_copy_json(item) for item in value]
    return value


@dataclass(frozen=True)
class _Entry:
    signature: tuple[int | bytes, ...]
    snapshot: Any  # None is a stable invalid snapshot.

    @property
    def size(self):
        return self.signature[2]


class HistoryIndex:
    """Thread-safe LRU; bounded by file count and combined input byte sizes.

    The byte budget is an input-size bound, not an exact Python heap estimate.
    Files larger than it are usable but uncached. Cache eviction affects
    performance only, never the query's complete filesystem scan.
    """

    def __init__(self, *, max_entries=12000, max_bytes=64 * 1024 * 1024):
        if max_entries < 0 or max_bytes < 0:
            raise ValueError("History cache limits must be non-negative")
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self._cache = OrderedDict()
        self._bytes = 0
        self._lock = RLock()

    def clear(self):
        with self._lock:
            self._cache.clear()
            self._bytes = 0

    def _remove(self, key):
        if (entry := self._cache.pop(key, None)) is not None:
            self._bytes -= entry.size

    def _remember(self, key, entry):
        self._remove(key)
        if not self.max_entries or entry.size > self.max_bytes:
            return
        self._cache[key] = entry
        self._bytes += entry.size
        while len(self._cache) > self.max_entries or self._bytes > self.max_bytes:
            _, expired = self._cache.popitem(last=False)
            self._bytes -= expired.size

    def _snapshot(self, key, path, read, validate):
        for _ in range(2):
            try:
                before = _signature(path)
            except OSError:
                self._remove(key)
                return None
            cached = self._cache.get(key)
            if cached is not None and cached.signature == before:
                self._cache.move_to_end(key)
                return cached.snapshot
            self._remove(key)
            try:
                file = Path(path)
                parsed = read(file)
                validated = validate(file, parsed)
                snapshot = (file, *validated) if validated is not None else None
            except OSError:
                # An I/O failure is not proof that the file is malformed.
                return None
            except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
                snapshot = None
            try:
                after = _signature(path)
            except OSError:
                return None
            if before == after:
                self._remember(key, _Entry(after, snapshot))
                return snapshot
            # Changed during reading: retry once rather than cache an
            # observation under a signature not describing its bytes.
        return None

    def groups(self, root, *, read, validate, project=None, wanted=None):
        """Return grouped snapshots in existing lexical filename order."""
        source = Path(root)
        # Strings avoid Path.relative_to/hash work for every unchanged entry.
        # Keep source spelling for caller-compatible returned paths.
        directory = str(source.absolute())
        families = {}
        with self._lock:
            seen = set()
            for path in _history_files(source):
                key = (directory, path)
                seen.add(key)
                snapshot = self._snapshot(key, path, read, validate)
                if snapshot is not None:
                    file, family, profile, name, item = snapshot
                    if wanted is not None and wanted != family:
                        continue
                    if project is not None:
                        item = project(item)
                    try:
                        detached = (file, profile, _copy_json(name), _copy_json(item))
                    except RecursionError:
                        continue  # Malformed deeply nested payload.
                    families.setdefault(family, []).append(detached)
            # Other configured roots retain their entries subject to the
            # same global LRU budget; vanished files in this root are freed.
            for key in list(self._cache):
                if key[0] == directory and key not in seen:
                    self._remove(key)
        return families
