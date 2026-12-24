"""Standalone public SDK test for the synthetic semantic provider."""
from pathlib import Path
from researcher import Plugin, validate_provider, negotiate_presentation
from researcher.semantic import validate_semantic, semantic_catalog
from presenter import KEY, ARTIFACT, presentation

HERE = Path(__file__).resolve().parent
manifest = validate_provider(HERE / "provider.json", required_methods=("explorer.runs", "explorer.detail", "explorer.artifact", "explorer.presentation"))
assert negotiate_presentation(manifest) == "researcher.presentation/1"
plugin = Plugin(HERE / "provider.json")
assert plugin.call("explorer.runs", live=False)["runs"][0]["id"] == KEY
assert plugin.call("explorer.detail", key=KEY)["loops"][0]["steps"][0]["metrics"] == {"candidate": 1.25, "baseline": 4.0}
assert len(plugin.call("explorer.artifact", key=KEY, handle=ARTIFACT)["observations"]) == 4
for view in semantic_catalog()["views"]:
    declaration = plugin.call("explorer.presentation", key=KEY, view=view)
    validate_semantic(declaration, resource_id=KEY, view=view)
    assert declaration == presentation(view)
print("Legacy and native read-only semantic provider checks passed")
