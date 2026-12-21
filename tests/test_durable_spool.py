import hashlib
from pathlib import Path

from core.artifacts.spool import ArtifactSpool


def test_outage_recovery(tmp_path):
    class Backend:
        backend_name = "s3"
        def __init__(self):
            self.down = True
            self.data = {}
        def put_file(self, path, key):
            if self.down:
                raise OSError("unavailable")
            self.data[key] = Path(path).read_bytes()
            return "s3://" + key
    class Metadata:
        def put(self, record):
            self.record = record
    data = b"scientific evidence"
    record = {"artifact_id": "abc", "sha256": hashlib.sha256(data).hexdigest()}
    spool = ArtifactSpool(tmp_path)
    folder = spool.stage("artifact/abc", record, data=data)
    backend, metadata = Backend(), Metadata()
    location = lambda b, k, u: {"storage_key": k}
    assert spool.flush(backend, metadata, location)
    assert (folder / "payload").read_bytes() == data
    backend.down = False
    assert not ArtifactSpool(tmp_path).flush(backend, metadata, location)
    assert metadata.record["upload_status"] == "uploaded"
    assert backend.data["artifact/abc"] == data
    assert not folder.exists()


def test_corruption_preserves_pending(tmp_path):
    spool = ArtifactSpool(tmp_path)
    folder = spool.stage("k", {"artifact_id": "a", "sha256": hashlib.sha256(b"ok").hexdigest()}, data=b"ok")
    (folder / "payload").write_bytes(b"corrupt")
    assert "checksum" in spool.flush(None, None, None)[0]
    assert folder.exists()
