"""Legacy presentation mapping preserves scientific and resource boundaries."""
import copy
import json

import pytest

from researcher.semantic import validate_semantic
from web.semantic_adapter import adapt_legacy_detail, MAX_ITEMS


def mapped(detail, source="provider", view="overview", **kwargs):
    result = adapt_legacy_detail(detail, source=source, view=view,
                                 resource_id="resource-1", **kwargs)
    validate_semantic(result.envelope, resource_id="resource-1", view=view)
    declared = {item["ref"] for model in result.envelope["models"]
                if model["type"] in ("artifact_list", "evidence_list")
                for item in model["items"]}
    assert set(result.artifacts) <= declared
    assert set(result.selections) <= declared
    assert not result.envelope["actions"]
    return result


def models(result, kind):
    return [model for model in result.envelope["models"] if model["type"] == kind]


def items(result, kind):
    return [item for model in models(result, kind) for item in model["items"]]


def provider_fixture():
    return {"title": "Forecast study", "profile": "local", "loops": [{
        "title": "Loop 1", "steps": [{"title": "Verification", "stage": "verify",
        "status": "succeeded", "summary": "Stored assessment", "date": "2025-01-02",
        "metrics": {"MAE": .42, "count": 0}, "total": 12,
        "presentation": {"unit": "points", "guide": "Recorded guide",
                         "columns": {"MAE": {"label": "Error", "description": "Held-out error", "file": "heldout"}}},
        "files": [{"name": "heldout", "handle": "heldout.json"},
                  {"name": "scores", "value": [0, 1, {"score": .42}]},
                  {"name": "missing", "path": "/tmp/arbitrary"},
                  {"name": "bad", "handle": "../escape"},
                  {"name": "uri", "handle": "https://external.invalid/file"}],
        "state": {"research_direction": "Measure accuracy", "events": [{"status": "saved"}]},
        "groups": {"saved": [["a", 1]]}, "output": {"evidence": {"correct": 12}}}]}]}


def record_fixture():
    return {"profile_name": "lab", "run": {
        "record": {"title": "Record", "metadata": {"proposal": {"hypothesis": "X improves Y"}}},
        "summary": {"proposal_name": "Record", "assessment": "Result inconclusive",
                    "hypothesis_supported": False, "primary_metric_name": "loss",
                    "primary_metric_value": .35, "created_at": "2025-01-02"},
        "text_panels": [{"title": "Blank", "body": ""},
                        {"title": "Evaluation", "body": "Evaluation text"},
                        {"title": "Methods", "body": "Methods text"}],
        "family": {"runs": [{"record_id": "related", "title": "Related"},
                            {"record_id": "other", "profile": "not-lab", "title": "Other"}]},
        "handoff": {"draft": {"prompt_preview": "draft text"}},
        "proposal_seed": {"draft": {"proposal": "seed"}}},
        "backend": {"mongo": {"artifacts": [{"file_name": "weights", "uri": "file:///private"}]},
                    "neo4j": {"nodes": [{"entity_type": "record", "key": "x", "label": "X"},
                                        {"entity_type": "record", "key": "y", "label": "Y"}],
                              "edges": [{"source_type": "record", "source_key": "x", "target_type": "record",
                                         "target_key": "y", "relation_type": "relates"},
                                        {"source_type": "record", "source_key": "x", "target_type": "record",
                                         "target_key": "missing"}]}}}


@pytest.mark.parametrize("source", ["provider", "history", "journal", "archive", "execution", "record"])
@pytest.mark.parametrize("view", ["overview", "workflow", "evidence", "diagnostics"])
def test_all_sources_views_validate_without_mutation(source, view):
    detail = record_fixture() if source == "record" else provider_fixture()
    original = copy.deepcopy(detail)
    result = mapped(detail, source, view, scope_id=source)
    assert result.envelope["state"] == "ready"
    assert detail == original
    assert result == mapped(detail, source, view, scope_id=source)


def test_metrics_are_exact_not_speculative_and_link_declared_evidence():
    result = mapped(provider_fixture())
    error, count = models(result, "metric_comparison")
    assert error["label"] == "Error"
    assert error["unit"] == "points"
    assert error["value"] == .42
    assert error["comparison"]["status"] == "unknown" and "baseline" not in error
    assert error["objective"] == {"kind": "unknown"}
    assert "Held-out error" in error["description"] and "Recorded guide" in error["description"]
    heldout = items(result, "artifact_list")[0]
    assert error["evidence_refs"] == [heldout["ref"]]
    assert count["value"] == 0 and count["format"]["kind"] == "count" and count["denominator"] == 12


def test_opaque_handles_are_scoped_read_only_and_bound_to_raw_revision():
    detail = provider_fixture()
    first = mapped(detail, scope_id="provider1~local")
    second = mapped(detail, scope_id="provider2~local")
    assert set(first.artifacts).isdisjoint(second.artifacts)
    files = items(first, "artifact_list")
    assert first.artifacts[files[0]["handle"]]["handle"] == "heldout.json"
    assert first.artifacts[files[1]["handle"]]["value"] == [0, 1, {"score": .42}]
    assert all("handle" not in item and item["availability"] == "unavailable" for item in files[2:])
    assert all(value["kind"] != "provider" for value in mapped(detail, "history").artifacts.values())
    first.artifacts[files[1]["handle"]]["value"][2]["score"] = 99
    assert detail["loops"][0]["steps"][0]["files"][1]["value"][2]["score"] == .42
    detail["loops"][0]["steps"][0]["metrics"]["MAE"] = .41
    assert mapped(detail).envelope["resource"]["revision"] != first.envelope["resource"]["revision"]


def test_missing_numerics_and_ratio_are_not_guessed():
    detail = provider_fixture()
    step = detail["loops"][0]["steps"][0]
    step.update(metrics={"zero": 0.0, "fraction": .25, "negative": -.5, "boolean": True,
                         "nan": float("nan"), "huge": 2**80, "none": None,
                         "text": "12"}, total=None, presentation={"format": "ratio"})
    result = mapped(detail)
    metrics = {model["label"]: model for model in models(result, "metric_comparison")}
    assert metrics["zero"]["value"] == 0
    assert metrics["fraction"]["format"]["kind"] == "fraction"
    assert metrics["negative"]["format"]["kind"] == "decimal"
    for key in ("boolean", "nan", "huge", "none", "text"):
        assert metrics[key]["value"] is None and metrics[key]["missing_reason"]


def test_explicit_extension_metric_metadata_only():
    detail = provider_fixture()
    step = detail["loops"][0]["steps"][0]
    step["stage"] = "custom"
    step["state"]["extensions"] = {"custom": {"loss": 0.3, "private": 9}}
    step["state"]["extension_metadata"] = {"custom": {"evidence": {
        "loss": {"kind": "metric", "unit": "points", "objective": "minimize", "description": "Explicit declaration"}}}}
    metrics = {m["label"]: m for m in models(mapped(detail, "history"), "metric_comparison")}
    assert metrics["loss"]["objective"] == {"kind": "minimize"}
    assert metrics["loss"]["unit"] == "points" and "private" not in metrics


def test_real_queue_projection_current_stage_and_pending_are_distinct():
    from web.progress import execution
    job = {"id": "j", "stage": "collect-smoke", "state": "queued", "host": "worker",
           "dependency_status": "blocked", "blocked_reason": "Waiting for sample",
           "stages": ["smoke", "collect-smoke", "publish"],
           "results": {"smoke": {"metrics": {"samples": 2}}},
           "request": {"task": "forecast", "request_id": "r"}}
    detail = execution(job, [], local=False)
    overview = mapped(detail, "execution")
    assert models(overview, "status")[0]["status"] == "blocked"
    workflow = mapped(detail, "execution", "workflow")
    events = models(workflow, "timeline")[0]["events"]
    assert [item["status"] for item in events] == ["succeeded", "blocked", "pending"]
    assert [item["observed"] for item in events] == [True, True, False]
    assert workflow.selections[events[1]["ref"]] == {"loop": 0, "step": 1}
    progress = models(workflow, "progress")[0]
    assert (progress["completed"], progress["total"]) == (1, 3)


def test_exact_stage_selection_default_active_in_last_loop_and_missing():
    detail = provider_fixture()
    detail["loops"].append({"title": "Loop 2", "steps": [
        {"stage": "first", "status": "failed", "title": "Failed first", "metrics": {"loss": 2}},
        {"stage": "second", "status": "completed", "title": "Later", "metrics": {"loss": 1}}]})
    default = mapped(detail, "history")
    assert models(default, "status")[0]["label"] == "Failed first"
    explicit = mapped(detail, "history", loop=1, step=1)
    assert models(explicit, "metric_comparison")[0]["value"] == 1
    assert mapped(detail, "history", loop=3, step=0).envelope["state"] == "unavailable"
    detail["loops"].append({"steps": []})
    assert mapped(detail, "history").envelope["state"] == "unavailable"


def test_record_section_and_artifact_selection_without_fake_timeline():
    detail = record_fixture()
    selected = mapped(detail, "record", loop=0, step=1)
    assert any(item["value"] == "Methods text" for m in models(selected, "diagnostics") for item in m["items"])
    assert items(selected, "evidence_list")[0]["label"] == "Methods"
    assert not models(selected, "timeline")
    assets = mapped(detail, "record", loop=0, step=2)
    blob = items(assets, "artifact_list")[0]
    assert blob["availability"] == "unavailable" and "handle" not in blob
    refs = items(assets, "resource_list")
    assert len(refs) == 1 and assets.resource_links[refs[0]["ref"]] == {"profile": "lab", "record_id": "related"}
    graph = models(assets, "graph")[0]
    assert len(graph["nodes"]) == 2 and len(graph["edges"]) == 1
    assert models(assets, "hypothesis")[0]["status"] == "inconclusive"
    assert mapped(detail, "record", loop=1, step=0).envelope["state"] == "unavailable"


def test_bounded_projection_and_malformed_fields():
    detail = provider_fixture()
    step = detail["loops"][0]["steps"][0]
    step["status"] = {"unknown": "malformed"}
    step["date"] = "2025-wrong-date"
    step["metrics"] = {str(i): i for i in range(110)}
    step["files"] = [{"name": "too-big", "value": "a" * 130_000 * 2}] + [
        {"name": str(i), "value": {"value": i}} for i in range(MAX_ITEMS+5)]
    result = mapped(detail)
    assert result.envelope["state"] == "partial"
    assert len(result.envelope["models"]) <= 90
    assert len(json.dumps(result.envelope).encode()) < 512 * 1024
    files = items(result, "artifact_list")
    assert len(files) == MAX_ITEMS and files[0]["availability"] == "unavailable"
    assert models(result, "status")[0]["status"] == "unknown"


def test_invalid_scope_inputs_and_empty_details():
    for kwargs in ({"source": "invalid"}, {"view": "missing"}, {"resource_id": "../path"}):
        params = {"source": "history", "view": "overview", "resource_id": "valid"}
        params.update(kwargs)
        with pytest.raises(ValueError):
            adapt_legacy_detail({}, **params)
    assert mapped({}, "history").envelope["state"] == "empty"
    assert mapped({}, "history", loop=0, step=0).envelope["state"] == "unavailable"
    assert mapped({"mixed": {1: "one", "2": "two"}}, "history").envelope["state"] == "unavailable"


def test_remote_queue_pending_stage_is_not_observed():
    from web.progress import execution
    job = {"id": "j", "stage": "train", "state": "running", "host": "remote",
           "stages": ["train", "publish"], "results": {},
           "request": {"task": "forecast", "request_id": "r"}}
    result = mapped(execution(job, [], local=False), "provider", "workflow")
    events = models(result, "timeline")[0]["events"]
    assert events[0]["observed"] is True
    assert events[1]["status"] == "pending" and events[1]["observed"] is False
    assert models(result, "status")[0]["status"] == "running"


def test_result_failed_evidence_and_implicit_metric_file_alias():
    detail = provider_fixture()
    step = detail["loops"][0]["steps"][0]
    step["files"].append({"name": "count", "value": 0})
    step["output"]["experiment_results"] = [{"proposal_name": "incomplete result",
               "evidence_status": "partial", "metrics": {"loss": .001}}]
    result = mapped(detail)
    by_name = {model["label"]: model for model in models(result, "metric_comparison")}
    assert by_name["count"]["evidence_refs"] == [items(result, "artifact_list")[-1]["ref"]]
    assert by_name["loss"]["value"] is None
    assert "failed or incomplete evidence" in by_name["loss"]["description"]
    evidence = next(item for item in items(result, "evidence_list") if item["label"] == "Experiment results")
    assert result.artifacts[evidence["handle"]]["value"][0]["metrics"]["loss"] == .001

def test_legacy_unicode_handle_preserves_existing_single_segment_without_path():
    detail = provider_fixture()
    step = detail["loops"][0]["steps"][0]
    step["files"].extend([{"name": "unicode", "handle": "sample ⅛.json"},
                          {"name": "traversal", "handle": ".."},
                          {"name": "windows path", "handle": "sub\\file"}])
    result = mapped(detail, scope_id="provider2")
    files = items(result, "artifact_list")
    assert result.artifacts[files[-3]["handle"]]["handle"] == "sample ⅛.json"
    assert "handle" not in files[-2] and "handle" not in files[-1]


def test_legacy_metric_history_preserved_without_inventing_comparability():
    detail = provider_fixture()
    detail["loops"][0]["steps"] = [
        {"title":"Reference","stage":"reference","status":"recorded","metrics":{"r":1}, "total":4,
         "presentation":{"unit":"correct","columns":{"r":{"series":"score"}}}},
        {"title":"Trial A","stage":"verify","status":"succeeded","metrics":{"a":3,"x":0.1}, "total":4,
         "presentation":{"unit":"correct","columns":{"a":{"series":"score"}}}},
        {"title":"Trial B","stage":"verify","status":"succeeded","metrics":{"b":7},"total":8,
         "presentation":{"unit":"correct","columns":{"b":{"series":"score"}}}},
        {"title":"Trial C","stage":"verify","status":"failed","metrics":{"c":None},"total":4,
         "presentation":{"unit":"correct","trend":False,"columns":{"c":{"series":"score"}}}},
    ]
    result = mapped(detail)
    tables = models(result,"comparison_table")
    assert len(tables)==1 and not models(result,"series")
    table = tables[0]
    assert table["comparison"]["status"]=="unknown"
    denominators = {col["denominator"]:col["id"] for col in table["columns"] if "denominator" in col}
    assert sorted(denominators)==[4,8]
    four,eight=denominators[4],denominators[8]
    assert [row["status"] for row in table["rows"]]==["recorded","succeeded","succeeded","failed"]
    assert "excluded" in table["rows"][0]["label"] and "excluded" in table["rows"][3]["label"]
    values = [{v["column_id"]:v["value"] for v in row["values"]} for row in table["rows"]]
    assert [row[four] for row in values]==[1,3,None,None]
    assert [row[eight] for row in values]==[None,None,7,None]
    for index,row in enumerate(table["rows"]):
        ref=row["evidence_refs"][0]
        assert result.selections[ref]=={"loop":0,"step":index}
        assert ref not in result.artifacts


def test_legacy_alias_collisions_preserve_both_values_and_settings():
    original=provider_fixture()
    steps=original["loops"][0]["steps"]
    steps[0]["metrics"]={"a":1,"b":2}
    steps[0]["presentation"].update(settings="Original configuration",columns={"a":{"series":"test"},"b":{"series":"test"}})
    steps.append({"title":"Other","metrics":{"c":3},"status":"recorded","presentation":{"columns":{"c":{"series":"test"}}}})
    result=mapped(original,loop=0,step=0)
    table=models(result,"comparison_table")[0]
    assert sorted(v["value"] for v in table["rows"][0]["values"] if v["value"] is not None)==[1,2]
    setting=next(i for i in items(result,"evidence_list") if i["label"]=="Original configuration")
    assert result.artifacts[setting["ref"]]["value"]==steps[0]["state"]
