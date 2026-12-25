"""Reproducibility evidence and resume guards using local deterministic fixtures."""
from __future__ import annotations

from copy import deepcopy
import json
import sqlite3
from pathlib import Path

import pytest

from researcher import journal_reproducibility, inspect_campaign, run, schema
from researcher.reproducibility import (
    ReproducibilityMismatch, capture_manifest, configuration_digest, file_evidence,
    refresh_manifest, resume_manifest, validate_manifest,
)


@pytest.fixture
def campaign(tmp_path):
    worker = tmp_path / "worker.py"
    worker.write_text("""
import json, random, sys
from pathlib import Path
req=json.load(sys.stdin)
with Path('calls.txt').open('a') as f:
    print(req['params']['step'], file=f)
state=req['params']['state']
score=random.Random(state['seed']).random()
print(json.dumps({"api":"researcher/1","result":{"score":score, "_view":{"metrics":{"score":score}}}}))
""")
    (tmp_path / "provider.json").write_text(json.dumps({
        "api": "researcher/1", "command": ["{python}", "worker.py"],
        "methods": ["measure"], "version": "fixture-1",
    }))
    data = tmp_path / "dataset.csv"
    data.write_text("x\n1\n")
    spec = {
        "api": "researcher/1", "providers": {"local": "provider.json"},
        "initial": {"seed": 7, "dataset_path": str(data)},
        "steps": [{"provider": "local", "method": "measure"} for _ in range(2)],
        "reproducibility_policy": "strict",
    }
    path = tmp_path / "campaign.json"
    path.write_text(json.dumps(spec))
    return path, spec, worker, data


@pytest.mark.parametrize("changed", ["worker", "dataset"])
def test_strict_sdk_resume_detects_inputs_before_second_provider_effect(campaign, tmp_path, changed):
    path, spec, worker, data = campaign
    db = tmp_path / "journal.db"
    first = run(path, db, limit=1)
    before = journal_reproducibility(db)
    assert len(before) == 1 and before[0]["status"] == "completed"
    assert before[0]["trials"][0]["manifest"]["scope"] == "trial"
    validate_manifest(before[0]["manifest"])
    assert "reproducibility" not in first
    target = worker if changed == "worker" else data
    original = target.read_text()
    target.write_text(original + ("\n# changed\n" if changed == "worker" else "2\n"))
    with pytest.raises(ReproducibilityMismatch, match="inputs changed"):
        run(path, db)
    assert (tmp_path / "calls.txt").read_text().splitlines() == ["0"]
    assert journal_reproducibility(db) == before
    target.write_text(original)
    second = run(path, db)
    assert second["score"] == first["score"]
    assert len(journal_reproducibility(db)) == 2


def test_annotated_variation_and_seeded_reproduction(campaign, tmp_path):
    path, spec, worker, data = campaign
    spec["reproducibility_policy"] = "annotate"
    path.write_text(json.dumps(spec))
    db = tmp_path / "annotate.db"
    first = run(path, db, limit=1)
    worker.write_text(worker.read_text() + "\n# intentional version change\n")
    second = run(path, db)
    history = journal_reproducibility(db)
    assert history[1]["manifest"]["resume"]["classification"] == "intentional_variation"
    assert "providers" in history[1]["manifest"]["resume"]["changed_fields"]
    assert run(path, tmp_path / "new.db")["score"] == first["score"] == second["score"]
    provider = history[0]["manifest"]["inputs"]["providers"]["value"]["local"]["value"]
    assert provider["remote_worker_source"]["status"] == "unknown"
    assert provider["provider_version"]["status"] == "declared"


def test_legacy_journal_has_no_fabricated_historic_manifest(campaign, tmp_path):
    path, spec, _, _ = campaign
    db = tmp_path / "old.db"
    key = inspect_campaign(path).key
    with sqlite3.connect(db) as connection:
        connection.execute("CREATE TABLE evidence (step INTEGER PRIMARY KEY,campaign TEXT,state TEXT)")
        connection.execute("INSERT INTO evidence VALUES (?,?,?)", (1, key, json.dumps(spec["initial"])))
    assert journal_reproducibility(db) == []
    run(path, db)
    history = journal_reproducibility(db)
    assert history[0]["step"] == 2
    assert history[0]["manifest"]["resume"]["classification"] == "legacy_incomplete"


def test_config_no_secret_values_and_file_mutation_preserves_pre_call_manifest(tmp_path):
    assert configuration_digest({"API_KEY": "private-a", "url": "https://name:pw@example.org/a?token=x", "seed": 1}) == configuration_digest(
        {"API_KEY": "private-b", "url": "https://other:pw2@example.org/a?token=y", "seed": 1}
    )
    assert configuration_digest({"seed": 1}) != configuration_digest({"seed": 2})
    source = tmp_path / "impl.py"
    source.write_text("x=1\n")
    state = {"implementations": [{"script_path": str(source), "code": "x=1\n"}]}
    before = capture_manifest(scope="graph_run", config={"password": "never-serialize-me"},
                              root=tmp_path, providers={}, state=state)
    assert "never-serialize-me" not in json.dumps(before)
    original = deepcopy(before["inputs"])
    source.write_text("x=2\n")
    after = refresh_manifest(before, state, root=tmp_path)
    assert after["inputs"] == original
    entry = after["resume_inputs"]["implementation"]["value"][0]
    assert entry["source_matches_file"] is False
    assert "implementation" in after["input_changes_during_effect"]
    source.unlink()
    missing = refresh_manifest(before, state, root=tmp_path)
    assert missing["resume_inputs"]["implementation"]["value"][0]["local"]["status"] == "unknown"
    assert file_evidence("s3://bucket/file")["status"] == "unknown"
    validate_manifest(after)
    assert schema("reproducibility-v1")["properties"]["schema_version"]["const"] == 1


def test_graph_trial_metadata_and_strict_dataset_resume(tmp_path, monkeypatch):
    from core.graph import builder, checkpoints
    data = tmp_path / "dataset.csv"
    data.write_text("x\n1\n")
    calls = []

    def collect(state, profile):
        calls.append("collect")
        return {"datasets": [{"file_path": str(data)}]}

    def trial(state, profile):
        calls.append("trial")
        # A provider cannot author the framework-owned manifest.
        return {"experiment_results": [{"experiment_id": "trial-1", "proposal_name": "p",
                                         "metrics": {"score": 1}, "reproducibility": {"spoofed": True}}],
                "reproducibility_manifest": {"spoofed": True}}

    monkeypatch.setattr(builder, "dev_path", lambda *parts: tmp_path.joinpath(*parts))
    monkeypatch.setitem(builder.STEP_REGISTRY, "collect_fixture", collect)
    monkeypatch.setitem(builder.STEP_REGISTRY, "trial_fixture", trial)
    profile = {"name": "fixture", "pipeline": {"steps": ["collect_fixture", "trial_fixture"]},
               "reproducibility_policy": "strict"}
    final = builder.build_graph(profile).invoke({"research_direction": "fixture"})
    assert final["experiment_results"][0]["reproducibility"] == {"spoofed": True}
    manifest = final["trial_reproducibility"][0]["manifest"]
    assert manifest["scope"] == "trial"
    assert manifest["inputs"]["dataset"]["status"] == "known"
    validate_manifest(manifest)
    assert "spoofed" not in final["reproducibility_manifest"]
    checkpoint = checkpoints.write_explicit(tmp_path / "snapshot.json", "trial_fixture", "fixture", final)
    state = json.loads(checkpoint.read_text())
    checkpoints.verify(state, "fixture", checkpoint)
    state["resume_completed_stages"] = state["completed_stages"]
    data.write_text("x\n2\n")
    with pytest.raises(ReproducibilityMismatch, match="dataset"):
        builder.build_graph(profile, start_node="trial_fixture", resume_state=state)
    assert calls == ["collect", "trial"]


def test_manifest_policy_rejects_invalid_value(tmp_path):
    manifest = capture_manifest(scope="graph_run", config={}, root=tmp_path, providers={})
    with pytest.raises(ValueError, match="policy"):
        resume_manifest(manifest, None, policy="unsafe")


def test_planned_step_seeds_and_config_file_evidence(campaign, tmp_path):
    path, spec, _, data = campaign
    spec["steps"][0]["config"] = {"seed": 12, "dataset_path": str(data)}
    spec["steps"][1]["config"] = {"seed": 24}
    path.write_text(json.dumps(spec))
    db = tmp_path / "seeds.db"
    run(path, db)
    manifests = [row["manifest"] for row in journal_reproducibility(db)]
    assert [m["inputs"]["seeds"]["value"]["seed"] for m in manifests] == [12, 24]
    assert manifests[0]["identity"]["run_id"] == manifests[1]["identity"]["run_id"]
    assert manifests[0]["identity"]["attempt_id"] != manifests[1]["identity"]["attempt_id"]
    second_db = tmp_path / "planned.db"
    run(path, second_db, limit=1)
    data.write_text("x\n7\n")
    with pytest.raises(ReproducibilityMismatch):
        run(path, second_db)


def test_invalid_legacy_reference_is_unknown_not_a_post_effect_failure(tmp_path):
    assert file_evidence("file://[malformed")["status"] == "unknown"
    manifest = capture_manifest(scope="graph_run", config={}, root=tmp_path, providers={})
    observed = refresh_manifest(manifest, {"implementations": [{"code": "\ud800", "script_path": "file://[bad"}]},
                                root=tmp_path)
    assert observed["resume_inputs"]["implementation"]["value"][0]["inline_source"]["status"] == "unknown"


def test_graph_profile_dataset_refs_survive_stage_refresh_and_actual_state_is_rechecked(tmp_path, monkeypatch):
    from core.graph import builder
    path = tmp_path / "profile-data.csv"
    path.write_text("a")
    monkeypatch.setattr(builder, "dev_path", lambda *parts: tmp_path.joinpath(*parts))
    monkeypatch.setitem(builder.STEP_REGISTRY, "fixture", lambda state, profile: {})
    profile = {"name": "fixture", "pipeline": {"steps": ["fixture"]},
               "dataset_path": str(path), "reproducibility_policy": "strict"}
    result = builder.build_graph(profile).invoke({"research_direction": "one"})
    assert result["reproducibility_manifest"]["resume_inputs"]["dataset"]["status"] == "known"
    compiled = builder.build_graph(profile, resume_state=result)
    path.write_text("changed")
    with pytest.raises(ReproducibilityMismatch, match="dataset"):
        compiled.invoke(result)


def test_trial_ledger_keeps_distinct_legacy_results_and_enrichment_input_evidence(tmp_path):
    from core.graph.reproducibility import bind_stage_manifest, validate_trial_ledger
    base = capture_manifest(scope="graph_run", config={}, root=tmp_path, providers={})
    rows = [{"proposal_name": "one", "metrics": {"score": 1}},
            {"proposal_name": "two", "metrics": {"score": 2}},
            {"score": 3}]
    first = bind_stage_manifest(base, {}, {"experiment_results": rows})
    originals = first["trial_reproducibility"]
    assert len({r["identity_hash"] for r in originals}) == 3
    changed = deepcopy(rows)
    changed[0]["metrics"]["score"] = 0.5
    enrichment = bind_stage_manifest(first["reproducibility_manifest"],
                                     {"experiment_results": rows, **first},
                                     {"experiment_results": changed})
    assert enrichment["trial_reproducibility"][0]["manifest"] == originals[0]["manifest"]
    validate_trial_ledger(enrichment["trial_reproducibility"], changed)
    new = bind_stage_manifest(first["reproducibility_manifest"], {"experiment_results": rows, **first},
                              {"experiment_results": changed}, new_trials=True)
    assert new["trial_reproducibility"][0]["manifest"]["inputs"] != {}  # independently rebound


def test_strict_planned_file_generated_by_prior_step_is_expected_evolution(campaign, tmp_path):
    path, spec, worker, _ = campaign
    data = tmp_path / "generated.csv"
    spec["steps"][1]["config"] = {"dataset_path": str(data)}
    path.write_text(json.dumps(spec))
    worker.write_text(worker.read_text().replace("state=req['params']['state']",
        "state=req['params']['state']\nif req['params']['step'] == 0: Path('generated.csv').write_text('generated')"))
    db = tmp_path / "generated.db"
    run(path, db, limit=1)
    first = journal_reproducibility(db)[0]["manifest"]
    assert first["inputs"]["configuration"] != first["resume_configuration"]
    assert "configuration" in first["input_changes_during_effect"]
    assert run(path, db)["score"]
