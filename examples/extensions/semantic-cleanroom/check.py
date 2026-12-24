"""Offline published-SDK and actual subprocess checks; no application checkout."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from researcher import (ContractError, Plugin, ProviderError, compile_semantic,
                        negotiate_presentation, semantic_catalog, validate_provider,
                        validate_semantic)
from presenter import ARTIFACT, KEY, KIND, REVISION, UNIT, VIEWS, artifact, presentation

HERE = Path(__file__).resolve().parent
METHODS = ("explorer.runs", "explorer.detail", "explorer.artifact", "explorer.presentation")


def expect_error(exc, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except exc as error:
        return str(error)
    raise AssertionError(f"Expected {exc.__name__}")


def mutations(declaration):
    unsupported = deepcopy(declaration)
    unsupported["sections"][0]["intent"] = "invented_calibration_widget"
    mismatch = deepcopy(declaration)
    mismatch["resource"]["id"] = "other-study"
    missing_reason = deepcopy(declaration)
    measurement = next(m for m in missing_reason["models"] if m["type"] == "metric_comparison")
    measurement["value"] = None
    return {"unsupported-intent": unsupported, "mismatched-resource": mismatch,
            "missing-measurement-reason": missing_reason}


def fixtures():
    views = {view: presentation(view) for view in VIEWS}
    return {**views, **mutations(views["overview"])}


def write_fixtures():
    folder = HERE / "fixtures"
    folder.mkdir(exist_ok=True)
    for name, payload in fixtures().items():
        (folder / (name + ".json")).write_text(
            json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")


def wire(method, **params):
    request = {"api": "researcher/1", "method": method, "params": params}
    response = subprocess.run([sys.executable, str(HERE / "worker.py")], cwd=HERE,
                              input=json.dumps(request), text=True, capture_output=True,
                              timeout=10, check=True)
    assert response.stderr == "", response.stderr
    document = json.loads(response.stdout)   # rejects any extra non-JSON stdout
    assert set(document) in ({"api", "result"}, {"api", "error"})
    assert document["api"] == "researcher/1"
    return document


def check():
    path = HERE / "provider.json"
    manifest = validate_provider(path, required_methods=METHODS)
    assert negotiate_presentation(manifest) == "researcher.presentation/1"
    plugin = Plugin(path)
    assert plugin.supports(*METHODS) and not plugin.supports("execute_experiment")
    assert tuple(semantic_catalog()["views"]) == VIEWS
    print("PASS manifest, version negotiation and catalog discovery")

    run_list = plugin.call("explorer.runs", live=False)
    assert run_list["alerts"] == []
    assert [r["id"] for r in run_list["runs"]] == [KEY]
    assert plugin.call("explorer.runs", live=True) == {"runs": [], "alerts": []}
    detail = plugin.call("explorer.detail", key=KEY)
    step = detail["loops"][0]["steps"][0]
    assert step["metrics"] == {"candidate": 1.0, "baseline": 5.0}
    assert step["files"][0]["handle"] == ARTIFACT
    assert step["output"]["decision"]["status"] == "proposed"
    rows_document = plugin.call("explorer.artifact", key=KEY, handle=ARTIFACT)
    assert rows_document == artifact() == wire("explorer.artifact", key=KEY, handle=ARTIFACT)["result"]
    rows = rows_document["observations"]
    assert len(rows) == len({r["id"] for r in rows}) == 6
    assert all(r["raw"] - r["calibrated"] == 5 for r in rows)
    for column, expected, error_key in (("raw", 5.0, "baseline_absolute_error"),
                                        ("calibrated", 1.0, "candidate_absolute_error")):
        assert all(abs(r[column] - r["reference"]) == r[error_key] for r in rows)
        assert sum(abs(r[column] - r["reference"]) for r in rows) / len(rows) == expected
    assert rows_document["unit"] == UNIT and rows_document["revision"] == REVISION
    print("PASS recorded discovery, legacy detail, scoped artifact and independent paired arithmetic")

    # Old provider manifest, same legacy methods, no native negotiation.
    with tempfile.TemporaryDirectory(prefix="old-provider-", dir=HERE) as tmp:
        old = Path(tmp)
        for name in ("worker.py", "presenter.py", "fixture.json"):
            shutil.copyfile(HERE / name, old / name)
        old_manifest = json.loads(path.read_text())
        del old_manifest["presentation_versions"]
        old_manifest["methods"].remove("explorer.presentation")
        old_path = old / "provider.json"
        old_path.write_text(json.dumps(old_manifest))
        assert negotiate_presentation(validate_provider(old_path)) is None
        old_plugin = Plugin(old_path)
        assert not old_plugin.supports("explorer.presentation")
        assert old_plugin.call("explorer.detail", key=KEY) == detail
        assert old_plugin.call("explorer.artifact", key=KEY, handle=ARTIFACT) == rows_document
    print("PASS old manifest (no native capability) retains legacy detail and artifact")

    for name, payload in fixtures().items():
        assert json.loads((HERE / "fixtures" / (name + ".json")).read_text()) == payload

    for view in VIEWS:
        d = plugin.call("explorer.presentation", key=KEY, view=view)
        assert d == presentation(view) == plugin.call("explorer.presentation", key=KEY, view=view)
        assert validate_semantic(d, resource_id=KEY, view=view, resource_kind=KIND) == d
        assert wire("explorer.presentation", key=KEY, view=view)["result"] == d
        assert d["resource"]["revision"] == rows_document["revision"]
        assert d["actions"] == []
        reference = next(m["items"][0] for m in d["models"] if m["type"] == "artifact_list")
        assert reference["handle"] == ARTIFACT and reference["availability"] == "available"
        print("PASS " + view + " offline, actual Plugin subprocess, raw JSON wire, repeatability")

    overview = presentation("overview")
    m = next(m for m in overview["models"] if m["type"] == "metric_comparison")
    assert m["value"] == rows_document["summary"]["candidate_mae"] == 1
    assert m["baseline"]["value"] == rows_document["summary"]["baseline_mae"] == 5
    assert m["objective"]["kind"] == "minimize" and m["unit"] == UNIT
    assert m["comparison"]["sample_size"] == 6
    assert m["comparison"]["protocol_id"] == rows_document["protocol_id"]
    table = next(m for m in presentation("evidence")["models"] if m["type"] == "comparison_table")
    assert [r["values"][1]["value"] for r in table["rows"]] == [7, 2]
    assert next(m for m in presentation("workflow")["models"] if m["type"] == "timeline")["events"][-1]["observed"] is False

    # Explicit valid incomplete evidence, without falsely asserting comparability.
    incomplete = deepcopy(overview)
    m = next(m for m in incomplete["models"] if m["type"] == "metric_comparison")
    m["value"] = None
    m["missing_reason"] = "Candidate readings unavailable in this alternate validator fixture."
    m["comparison"] = {"status": "unknown", "reason": "No paired candidate readings."}
    incomplete["state"] = "partial"
    incomplete["state_reason"] = "Candidate measurement unavailable"
    # Remove conclusions that would no longer be supported in this alternate case.
    for m in incomplete["models"]:
        if m["type"] == "finding":
            m["status"] = "inconclusive"
            m["text"] = "No lower-error claim while the candidate measurement is unavailable."
        elif m["type"] == "decision":
            m["text"] = "Proposed: recover candidate readings before comparison."
            m["rationale"] = "Candidate measurement unavailable."
            m["next_step"] = "Recover paired candidate readings."
            m["prerequisites"] = ["Recover source evidence."]
        elif m["type"] == "artifact_list":
            item = m["items"][0]
            item.pop("handle")
            item["availability"] = "unavailable"
            item["reason"] = "Source data unavailable in this alternate validator fixture."
    validate_semantic(incomplete, resource_id=KEY, view="overview", resource_kind=KIND)
    print("PASS valid partial/unknown comparator (not zero or winner)")

    for label, invalid in mutations(overview).items():
        message = expect_error(ContractError, validate_semantic, invalid,
                               resource_id=KEY, view="overview", resource_kind=KIND)
        print(f"PASS negative {label}: {message}")
        tolerant = compile_semantic(invalid, resource_id=KEY, view="overview", resource_kind=KIND)
        assert tolerant["issues"], tolerant
        if label == "mismatched-resource":
            assert tolerant["presentation"] is None, tolerant

    for method, params in [
        ("explorer.detail", {"key": "other-study"}),
        ("explorer.artifact", {"key": "other-study", "handle": ARTIFACT}),
        ("explorer.artifact", {"key": KEY, "handle": "../fixture.json"}),
        ("explorer.artifact", {"key": KEY, "handle": "."}),
        ("explorer.presentation", {"key": KEY, "view": "unsupported-view"}),
    ]:
        msg = expect_error(ProviderError, plugin.call, method, **params)
        assert "error" in wire(method, **params)
        print(f"PASS scoped request rejection {method}: {msg}")

    print("ALL CHECKS PASSED")


if __name__ == "__main__":
    if sys.argv[1:] == ["--write-fixtures"]:
        write_fixtures()
    elif not sys.argv[1:]:
        check()
    else:
        raise SystemExit("Usage: python check.py [--write-fixtures]")
