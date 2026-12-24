"""Optional capability discovery never changes the researcher/1 subprocess API."""
import json
import subprocess
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from researcher import Plugin, ContractError, validate_provider
from researcher.contracts import (ProviderManifest, SEMANTIC_PRESENTATION_API,
                                  describe_capabilities, negotiate_presentation,
                                  require_capabilities, schema)

ROOT = Path(__file__).resolve().parents[1]
OLD = {"api": "researcher/1", "command": ["{python}", "worker.py"],
       "methods": ["explorer.runs", "explorer.detail", "explorer.artifact"]}
NEW = {**OLD, "methods": [*OLD["methods"], "explorer.presentation"],
       "presentation_versions": [SEMANTIC_PRESENTATION_API]}


def manifest(tmp_path, data):
    path = tmp_path / "provider.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_legacy_declared_and_future_discovery(tmp_path):
    old = validate_provider(manifest(tmp_path, OLD))
    assert old.presentation_versions == ()
    assert negotiate_presentation(old) is None
    assert describe_capabilities(old)["explorer"] == ()
    assert describe_capabilities(old)["semantic_presentation"] == ("explorer.presentation",)
    new = validate_provider(manifest(tmp_path, NEW))
    assert negotiate_presentation(new) == SEMANTIC_PRESENTATION_API
    require_capabilities(new, "explorer", "semantic_presentation")
    future = validate_provider(manifest(tmp_path, {**NEW, "presentation_versions": ["researcher.presentation/2", "researcher.presentation/17"]}))
    assert negotiate_presentation(future) is None
    assert negotiate_presentation(future, ("researcher.presentation/2", "researcher.presentation/17")) == "researcher.presentation/17"
    assert describe_capabilities(future)["semantic_presentation"]
    with pytest.raises(ContractError, match="semantic_presentation"):
        require_capabilities(future, "semantic_presentation")
    assert negotiate_presentation(None) is None


@pytest.mark.parametrize("data", [
    {**OLD, "presentation_versions": [SEMANTIC_PRESENTATION_API]},
    {**OLD, "methods": NEW["methods"]},
    {**NEW, "presentation_versions": "researcher.presentation/1"},
    {**NEW, "presentation_versions": []},
    {**NEW, "presentation_versions": [SEMANTIC_PRESENTATION_API, SEMANTIC_PRESENTATION_API]},
    {**NEW, "presentation_versions": ["researcher/1"]},
    {**NEW, "presentation_versions": ["researcher.presentation/01"]},
    {**NEW, "presentation_versions": [False]},
    {**NEW, "presentation_versions": [f"researcher.presentation/{i}" for i in range(1,18)]},
])
def test_bad_optional_declaration_is_preflight_error_but_legacy_runtime_preserved(tmp_path, data):
    path = manifest(tmp_path, data)
    with pytest.raises(ContractError, match="presentation_versions"):
        validate_provider(path)
    assert not Draft202012Validator(schema("provider-v1")).is_valid(data)
    plugin = Plugin(path)
    assert plugin.supports("explorer.detail")
    assert negotiate_presentation(plugin.manifest) is None


def test_actual_native_wire_and_dependency_free_cli(tmp_path):
    path = manifest(tmp_path, NEW)
    (tmp_path / "worker.py").write_text('''import sys,json
req=json.load(sys.stdin)
assert req["api"] == "researcher/1"
if req["method"] == "explorer.presentation":
    assert req["params"] == {"key":"same-key","view":"overview"}
    result={"api":"researcher.presentation/1","resource":{"id":"same-key"}}
else:
    result={"legacy":True}
print(json.dumps({"api":req["api"],"result":result}))
''', encoding="utf-8")
    plugin = Plugin(path)
    assert plugin.call("explorer.detail", key="same-key") == {"legacy": True}
    assert plugin.call("explorer.presentation", key="same-key", view="overview")["resource"]["id"] == "same-key"
    result = subprocess.run([sys.executable, "-S", "-m", "researcher.contract_cli", "provider", str(path),
                             "--capability", "semantic_presentation"], cwd=ROOT, capture_output=True, text=True, check=True)
    output = json.loads(result.stdout)
    assert output["negotiated_presentation"] == SEMANTIC_PRESENTATION_API
    assert json.loads(result.stdout)["manifest"]["presentation_versions"] == [SEMANTIC_PRESENTATION_API]
    for valid in (OLD, NEW):
        assert Draft202012Validator(schema("provider-v1")).is_valid(valid)


def test_legacy_python_adapter_not_implicitly_native():
    class PythonAdapter:
        def presentation(self):
            raise AssertionError("must not invoke")
    assert describe_capabilities(PythonAdapter())["semantic_presentation"]
    assert ProviderManifest.parse(Path("legacy.json"), OLD).presentation_versions == ()


def test_generated_public_types_follow_schema_and_catalog():
    from tools.generate_semantic_types import generated, python_generated, OUTPUT, PY_OUTPUT, CATALOG, ts_type
    from researcher.semantic_types import PresentationEnvelope, SemanticMetricComparison
    expected = schema("semantic-presentation-v1")
    catalog = json.loads(CATALOG.read_text())
    assert OUTPUT.read_text() == generated(expected, catalog)
    assert PY_OUTPUT.read_text() == python_generated(expected)
    assert PresentationEnvelope.__required_keys__ == set(expected["required"])
    assert SemanticMetricComparison.__required_keys__ == set(expected["$defs"]["metric_comparison"]["required"])
    assert {component["model"] for component in catalog["components"]} == {
        ref["$ref"].split("/")[-1] for ref in expected["$defs"]["model"]["oneOf"]}
    with pytest.raises(ValueError, match="Unsupported schema reference"):
        ts_type({"$ref": "https://example.invalid/schema"})
    with pytest.raises(ValueError, match="Unsupported schema shape"):
        ts_type({"type": "unknown"})


def test_public_starter_actual_wire_and_cli():
    example = ROOT / "examples/extensions/semantic"
    subprocess.run([sys.executable, str(example / "check.py")], cwd=ROOT, check=True, capture_output=True, text=True)
    for command in (("catalog",), ("semantic-fixtures",), ("schema", "semantic-presentation-v1"), ("semantic", str(example / "overview.json"), "--resource-id", "heldout-trial", "--view", "overview")):
        response = subprocess.run([sys.executable, "-S", "-m", "researcher.contract_cli", *command], cwd=ROOT, check=True, capture_output=True, text=True)
        assert isinstance(json.loads(response.stdout), dict)
    invalid = subprocess.run([sys.executable, "-S", "-m", "researcher.contract_cli", "semantic", str(example / "overview.json"), "--resource-id", "different"], cwd=ROOT, capture_output=True, text=True)
    assert invalid.returncode == 2 and "resource" in invalid.stderr.casefold()
