import hashlib
import json
from pathlib import Path

import pytest

from researcher.storage import runtime_path
from tools.check_boundary import check


def test_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    src, dst = tmp_path / "dev", tmp_path / "external"
    config = tmp_path / ".config/researcher/storage.json"
    assert runtime_path(src) == src
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({str(src): str(dst)}))
    assert runtime_path(src / "notes/a") == dst / "notes/a"
    assert runtime_path(tmp_path / "developer") == tmp_path / "developer"
    config.write_text('{"relative": "other"}')
    with pytest.raises(ValueError):
        runtime_path(src)


def test_boundary():
    policy = {8: {hashlib.sha256(b"testword").hexdigest()}}
    for path, data in [("dev/a", b""), ("a.db-wal", b""), ("a.py", b"MyTest_Word"),
                       ("test-word.txt", b""), ("a.png", b"\0")]:
        assert check(path, data, policy, set())
    assert not check("sample.py", b"public", policy, set())
    assert not check("a.png", b"\0", policy, {hashlib.sha256(b"\0").hexdigest()})
