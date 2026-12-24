"""Exercise the SDK authoring CLI in process as well as the real subprocess tests.

These are user workflows, not just parser coverage: a new provider author can
inspect installed contracts, check an example, inspect the old journal and get
an actionable failure for a malformed declaration, entirely offline.
"""
import json
import sys
from pathlib import Path

import pytest

from researcher import run
from researcher.contract_cli import main

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/extensions/semantic"


def invoke(monkeypatch, capsys, *args):
    monkeypatch.setattr(sys, "argv", ["researcher-contract", *map(str, args)])
    main()
    captured = capsys.readouterr()
    assert not captured.err
    return json.loads(captured.out)


def test_discover_and_validate_native_and_legacy_command_workflows(monkeypatch, capsys, tmp_path):
    schemas = invoke(monkeypatch, capsys, "schema")["schemas"]
    assert "semantic-presentation-v1" in schemas and "view-v1" in schemas
    assert invoke(monkeypatch, capsys, "schema", "semantic-presentation-v1")["properties"]["api"]["const"] == "researcher.presentation/1"
    assert len(invoke(monkeypatch, capsys, "catalog")["components"]) == 18
    assert invoke(monkeypatch, capsys, "semantic-fixtures")["valid"]["api"] == "researcher.presentation/1"
    assert invoke(monkeypatch, capsys, "provider", EXAMPLE / "provider.json", "--capability", "semantic_presentation", "--require", "explorer.detail")["negotiated_presentation"] == "researcher.presentation/1"
    assert invoke(monkeypatch, capsys, "semantic", EXAMPLE / "overview.json", "--resource-id", "heldout-trial", "--view", "overview") == {"valid": True}
    legacy = tmp_path / "view.json"
    legacy.write_text(json.dumps({"title": "Legacy measured result", "metrics": {"rate": 0.5}, "presentation": {"format": "ratio"}}))
    assert invoke(monkeypatch, capsys, "view", legacy) == {"valid": True}
    hints = tmp_path / "hints.json"
    hints.write_text(json.dumps({"format": "ratio", "trend": False}))
    assert invoke(monkeypatch, capsys, "view", hints, "--presentation-only") == {"valid": True}
    campaign = ROOT / "examples/mae.json"
    prepared = invoke(monkeypatch, capsys, "campaign", campaign)
    assert prepared["api"] == "researcher/1" and prepared["steps"]
    journal = tmp_path / "example.db"
    run(campaign, journal)
    summary = invoke(monkeypatch, capsys, "journal", journal)
    assert summary["completed_steps"] > 0 and "state" not in summary
    inspected = invoke(monkeypatch, capsys, "journal", journal, "--state", "--reproducibility")
    assert isinstance(inspected["state"], dict) and isinstance(inspected["reproducibility"], list)


@pytest.mark.parametrize("args,needle", [
    (("schema", "invented-v7"), "Unknown schema"),
    (("provider", EXAMPLE / "provider.json", "--capability", "made_up"), "Unknown capability"),
    (("semantic", EXAMPLE / "overview.json", "--resource-id", "not-this-resource"), "resource"),
    (("semantic", EXAMPLE / "overview.json", "--view", "workflow"), "view"),
])
def test_offline_actionable_cli_errors(monkeypatch, capsys, args, needle):
    monkeypatch.setattr(sys, "argv", ["researcher-contract", *map(str, args)])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    result = capsys.readouterr()
    assert "Contract check failed" in result.err and needle.lower() in result.err.lower()
    assert not result.out


def test_unavailable_journal_and_invalid_json(monkeypatch, capsys, tmp_path):
    bad = tmp_path / "invalid.json"
    bad.write_text("{invalid")
    for args, expected in ((("journal", tmp_path / "missing.db"), "Unable to inspect journal"), (("semantic", bad), "Contract check failed")):
        monkeypatch.setattr(sys, "argv", ["researcher-contract", *map(str, args)])
        with pytest.raises(SystemExit) as error:
            main()
        assert error.value.code == 2 and expected in capsys.readouterr().err


def test_semantic_cli_resource_kind_assertion(monkeypatch, capsys):
    assert invoke(monkeypatch, capsys, "semantic", EXAMPLE / "overview.json",
                  "--resource-kind", "trial") == {"valid": True}
    monkeypatch.setattr(sys, "argv", ["researcher-contract", "semantic",
        str(EXAMPLE / "overview.json"), "--resource-kind", "study"])
    with pytest.raises(SystemExit) as result:
        main()
    assert result.value.code == 2
    assert "/resource/kind" in capsys.readouterr().err
