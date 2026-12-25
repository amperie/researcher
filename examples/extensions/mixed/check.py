"""Run the public SDK through two independent runtimes and a journal resume."""
from pathlib import Path
from tempfile import TemporaryDirectory

from researcher import inspect_campaign, journal_reproducibility, run

campaign = Path(__file__).with_name("campaign.json")
info = inspect_campaign(campaign, strict=True)
assert len(info.providers) == 2
with TemporaryDirectory() as temp:
    db = Path(temp) / "campaign.db"
    first = run(campaign, db, limit=1)
    assert len(first["values"]) == 8 and "mean" not in first
    final = run(campaign, db)
    assert abs(final["mean"] - sum(first["values"]) / 8) < 1e-12
    assert run(campaign, db) == final
    assert len(journal_reproducibility(db)) == 2
    print("Mixed provider run and resume passed")
