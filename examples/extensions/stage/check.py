"""Offline provider-method protocol smoke; graph lifecycle uses documented CLI."""
from pathlib import Path
from researcher import Plugin, validate_provider

manifest = Path(__file__).with_name("provider.json")
assert validate_provider(manifest, required_methods=["measure", "report"])
provider = Plugin(manifest)
measurement = provider.call("measure", state={"research_direction": "fixture"}, config={"seed": 31}, context={})
assert isinstance(measurement["score"], float)
finding = provider.call("report", state={"extensions": {"domain_measure": measurement}}, config={}, context={})
assert "Deterministic fixture" in finding["finding"]
print("Custom stage protocol passed")
