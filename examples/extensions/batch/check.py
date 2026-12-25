"""Run one disposable CPU job; no GPU, SSH, service or live storage."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from researcher import inspect_campaign, journal_reproducibility, run

root = Path(__file__).resolve().parent
os.chdir(root)  # hosts.json cwd is explicitly relative to the controller.
campaign = root / "campaign.json"
assert inspect_campaign(campaign, strict=True).batch
with TemporaryDirectory() as temp:
    db = Path(temp) / "batch.db"
    initial = run(campaign, db, limit=1)
    assert isinstance(initial["value"], float)
    final = run(campaign, db)
    assert final["_view"]["metrics"]["value"] == initial["value"]
    assert run(campaign, db) == final
    assert len(journal_reproducibility(db)) == 2
    print("CPU batch run and resume passed")
