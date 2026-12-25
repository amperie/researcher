"""History cache coherence and optional workspace cursor contract."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

from fastapi.testclient import TestClient

from web import progress
from web.app import app
from web.history_index import HistoryIndex


def write(folder, name, family="one", *, value=1, stage="evaluate"):
    item = {
        "stage": stage, "date": name, "writes": ["metrics"],
        "state": {"root_run_family_id": family, "research_direction": family,
                  "metrics": {"value": value}},
    }
    path = folder / f"{name}.json"
    path.write_text(json.dumps(item))
    return path


def setup_index(tmp_path, monkeypatch, **kwargs):
    folder = tmp_path / "dev/state/example/history"
    folder.mkdir(parents=True)
    index = HistoryIndex(**kwargs)
    monkeypatch.setattr(progress, "_history_index", index)
    reader = Mock(wraps=progress.read)
    monkeypatch.setattr(progress, "read", reader)
    return folder, index, reader


def values(groups):
    return [event["state"]["metrics"]["value"] for items in groups.values() for *_, event in items]


def test_incremental_history_inplace_replace_delete_insert_and_mutation_isolation(tmp_path, monkeypatch):
    folder, _, reader = setup_index(tmp_path, monkeypatch)
    a = write(folder, "001")
    b = write(folder, "002", value=2)
    first = progress.history(tmp_path)
    assert values(first) == [1, 2]
    assert reader.call_count == 2

    next(iter(first.values()))[0][-1]["state"]["metrics"]["value"] = 99
    assert values(progress.history(tmp_path)) == [1, 2]
    assert reader.call_count == 2

    original = a.stat()
    # Same size and restored mtime; ctime must invalidate the cached record.
    write(folder, "001", value=3)
    os.utime(a, ns=(original.st_atime_ns, original.st_mtime_ns))
    assert values(progress.history(tmp_path)) == [3, 2]
    assert reader.call_count == 3

    replacement = write(folder, "replacement", value=4)
    replacement.replace(b)
    assert values(progress.history(tmp_path)) == [3, 4]
    assert reader.call_count == 4

    a.unlink()
    write(folder, "003", "two", value=5)
    assert values(progress.history(tmp_path)) == [4, 5]
    assert reader.call_count == 5
    assert values(progress.history(tmp_path)) == [4, 5]
    assert reader.call_count == 5


def test_stable_corrupt_negative_cache_repair_and_transient_read(tmp_path, monkeypatch):
    folder, _, reader = setup_index(tmp_path, monkeypatch)
    good = write(folder, "001")
    bad = folder / "002.json"
    bad.write_text("{invalid")
    malformed = folder / "003.json"
    malformed.write_text(json.dumps({"state": [], "writes": 0}))
    assert values(progress.history(tmp_path)) == [1]
    assert values(progress.history(tmp_path)) == [1]
    assert reader.call_count == 3
    write(folder, "002", value=2)
    assert values(progress.history(tmp_path)) == [1, 2]
    assert reader.call_count == 4

    original = progress.read
    def transient(path):
        if path == good:
            raise OSError("temporary I/O issue")
        return original(path)
    write(folder, "001", value=3)
    monkeypatch.setattr(progress, "read", transient)
    assert values(progress.history(tmp_path)) == [2]
    monkeypatch.setattr(progress, "read", original)
    assert values(progress.history(tmp_path)) == [3, 2]


def test_concurrent_readers_same_process_parse_once_and_detach(tmp_path, monkeypatch):
    folder, _, reader = setup_index(tmp_path, monkeypatch)
    for i in range(10):
        write(folder, f"{i:03d}", value=i)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: progress.history(tmp_path), range(4)))
    assert reader.call_count == 10
    assert all(values(group) == list(range(10)) for group in results)
    next(iter(results[0].values()))[0][-1]["state"]["metrics"]["value"] = 99
    assert values(results[1]) == list(range(10))


def test_stable_signature_retry_when_file_changes_during_read(tmp_path, monkeypatch):
    folder, _, reader = setup_index(tmp_path, monkeypatch)
    a = write(folder, "001")
    def moving(path):
        data = reader(path)
        if reader.call_count == 1:
            write(folder, "001", value=7)
        return data
    monkeypatch.setattr(progress, "read", moving)
    assert values(progress.history(tmp_path)) == [7]
    assert values(progress.history(tmp_path)) == [7]
    assert reader.call_count == 2
    assert a.exists()


def test_cache_capacity_and_root_scope(tmp_path, monkeypatch):
    folder, index, reader = setup_index(tmp_path, monkeypatch, max_entries=1)
    write(folder, "001")
    write(folder, "002", value=2)
    assert values(progress.history(tmp_path)) == [1, 2]
    assert len(index._cache) == 1
    assert index._bytes <= index.max_bytes
    assert values(progress.history(tmp_path)) == [1, 2]
    assert reader.call_count == 4
    other = tmp_path / "other"
    other_folder = other / "dev/state/example/history"
    other_folder.mkdir(parents=True)
    write(other_folder, "001", value=9)
    assert values(progress.history(other)) == [9]
    assert values(progress.history(tmp_path)) == [1, 2]
    index.clear()
    assert not index._cache
    assert index._bytes == 0
    index.max_bytes = 1
    assert values(progress.history(tmp_path)) == [1, 2]  # oversize usable, uncached
    assert not index._cache


def test_optional_cursor_pages_legacy_wire_and_keyset_insert(tmp_path, monkeypatch):
    folder, _, _ = setup_index(tmp_path, monkeypatch)
    monkeypatch.setattr(progress, "ROOT", tmp_path)
    monkeypatch.setattr(progress, "execution_queue", lambda: None)
    monkeypatch.setattr(progress, "extensions", lambda: [])
    monkeypatch.setattr(progress, "journals", lambda: {})
    write(folder, "001", "one")
    write(folder, "002", "two")
    write(folder, "003", "three")
    with TestClient(app) as client:
        legacy = client.get("/workspace/runs").json()
        assert set(legacy) == {"runs", "alerts"}
        assert [row["title"] for row in legacy["runs"]] == ["One", "Two", "Three"]

        first = client.get("/workspace/runs", params={"limit": 1}).json()
        assert [row["title"] for row in first["runs"]] == ["Three"]
        assert first["next_cursor"]
        # A new row newer than the cursor doesn't shift the already visited
        # page, and a new older row can appear in the continuing feed.
        write(folder, "004", "new")
        write(folder, "000", "old")
        second = client.get("/workspace/runs", params={"limit": 2, "cursor": first["next_cursor"]}).json()
        assert [row["title"] for row in second["runs"]] == ["Two", "One"]
        third = client.get("/workspace/runs", params={"limit": 2, "cursor": second["next_cursor"]}).json()
        assert [row["title"] for row in third["runs"]] == ["Old"]
        assert third["next_cursor"] is None

        for params in ({"limit": 0}, {"limit": 501}, {"cursor": "x"},
                       {"limit": 1, "cursor": "invalid!"}, {"limit": 1, "live": True, "cursor": first["next_cursor"]}):
            assert client.get("/workspace/runs", params=params).status_code == 422


def test_page_ties_and_duplicate_rows_not_dropped():
    rows = [{"id": "a", "last": "same", "title": "a"}, {"id": "b", "last": "same", "title": "b1"},
            {"id": "b", "last": "same", "title": "b2"}, {"id": "b", "last": "same", "title": "b2"}]
    cursor = None
    paged = []
    expected = progress._paginate_runs(rows, [], live=False, limit=500, cursor=None)["runs"]
    for _ in range(4):
        rows.reverse()  # Provider enumeration can change between pages.
        result = progress._paginate_runs(rows, [], live=False, limit=1, cursor=cursor)
        paged.extend(result["runs"])
        cursor = result["next_cursor"]
    assert paged == expected
    assert sum(row["title"] == "b2" for row in paged) == 2
    assert paged[-1]["id"] == "a"
    assert cursor is None
