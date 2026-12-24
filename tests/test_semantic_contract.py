"""Independent structural and semantic contract checks, no running UI or plugins."""
from copy import deepcopy
from importlib.resources import files
import json

import pytest
from jsonschema import Draft202012Validator

from researcher import ContractError
from researcher.semantic import validate_semantic, compile_semantic, semantic_catalog, semantic_fixtures


FIXTURE = json.loads(files("researcher").joinpath("semantic-fixtures-v1.json").read_text())
SCHEMA = json.loads(files("researcher.schemas").joinpath("semantic-presentation-v1.json").read_text())


def document():
    return deepcopy(FIXTURE["valid"])


def change(doc, pointer, replacement):
    fields = pointer.strip("/").split("/")
    obj = doc
    for key in fields[:-1]:
        obj = obj[int(key)] if isinstance(obj, list) else obj[key]
    key = int(fields[-1]) if isinstance(obj, list) else fields[-1]
    obj[key] = replacement


def only(doc, ids):
    """Keep independent forms/refs where explicitly selected."""
    doc["models"] = [m for m in doc["models"] if m["id"] in ids]
    doc["sections"] = [s for s in doc["sections"] if s["model_ref"] in ids]
    doc["actions"] = []
    return doc


def test_schema_catalog_and_all_model_examples_match():
    validator = Draft202012Validator(SCHEMA)
    validator.check_schema(SCHEMA)
    original = document()
    before = deepcopy(original)
    validator.validate(original)
    assert validate_semantic(original, resource_id="trial-12", view="overview", resource_kind="trial") is original
    assert original == before
    compiled = compile_semantic(original, resource_id="trial-12", view="overview")
    assert compiled == {"presentation": original, "issues": [], "unavailable_sections": [], "fallback": False}
    compiled["presentation"]["models"][0]["text"] = "changed"
    assert original == before
    catalog = semantic_catalog()
    components = catalog["components"]
    assert len(components) == 18 == len(SCHEMA["$defs"]["model"]["oneOf"])
    assert {c["model"] for c in components} == {m["type"] for m in original["models"]}
    for i, c in enumerate(components):
        assert c["intent"] == original["sections"][i]["intent"]
        assert c["schema_ref"] == "#/$defs/" + c["model"]
        assert c["example"]["pointer"] == f"/valid/models/{i}"
        assert c["negative"]["case"] in {case["id"] for case in FIXTURE["negative"]}
        assert c["accessibility"] and c["responsive"] and isinstance(c["events"], list)
        assert c["required"] == SCHEMA["$defs"][c["model"]]["required"]
    catalog["components"].clear()
    assert len(semantic_catalog()["components"]) == 18
    fixture = semantic_fixtures()
    assert fixture == FIXTURE
    fixture["valid"]["models"].clear()
    assert len(semantic_fixtures()["valid"]["models"]) == 18


@pytest.mark.parametrize("case", FIXTURE["negative"], ids=lambda c: c["id"])
def test_each_model_has_concrete_negative_and_localized_failure(case):
    doc = document()
    change(doc, case["path"], case["value"])
    with pytest.raises(ContractError):
        validate_semantic(doc)
    before = deepcopy(doc)
    compiled = compile_semantic(doc)
    assert compiled["fallback"] is False
    assert compiled["issues"] and compiled["unavailable_sections"]
    output = compiled["presentation"]
    assert output["state"] == "partial"
    assert len(output["models"]) < len(doc["models"])
    assert len(output["sections"]) < len(doc["sections"])
    assert validate_semantic(output) is output
    assert doc == before


@pytest.mark.parametrize("path,value", [
    ("/api", "researcher/1"),
    ("/api", "researcher.presentation/2"),
    ("/resource/id", "other-id"),
    ("/resource/id", "run\n"),
    ("/resource/kind", "wrong"),
    ("/resource/revision", ""),
    ("/view", "not-a-slot"),
    ("/state", "unknown"),
    ("/title", None),
    ("/models", None),
    ("/actions", {}),
    ("/extensions", {"unscoped": "value"}),
    ("/script", "document.write()"),
])
def test_invalid_root_or_identity_falls_back_not_partial(path, value):
    doc = document()
    change(doc, path, value)
    with pytest.raises(ContractError):
        validate_semantic(doc, resource_id="trial-12", view="overview")
    result = compile_semantic(doc, resource_id="trial-12", view="overview")
    assert result["fallback"] and result["presentation"] is None
    assert result["issues"] and isinstance(result["issues"][0]["path"], str)


@pytest.mark.parametrize("doc", [None, [], {}, "bad", 0])
def test_non_document_root(doc):
    with pytest.raises(ContractError):
        validate_semantic(doc)
    assert compile_semantic(doc)["fallback"]


def test_optional_section_modes_unknown_models_and_invalid_actions_isolate():
    doc = document()
    doc["models"].append({"id":"unknown","type":"dangerous_dynamic_component","script":"doEffect()"})
    doc["sections"].append({"id":"unknown-slot","intent":"understand_finding","model_ref":"unknown","priority":"primary","disclosure":"default"})
    doc["sections"][4]["options"] = {"mode":"graph"}  # series disallows graph
    doc["actions"][1]["resource_ref"] = "wrong-provider~trial-12"
    doc["actions"][0]["args"] = {"arbitrary_url":"https://bad.invalid"}
    result = compile_semantic(doc)
    assert not result["fallback"]
    out = result["presentation"]
    assert out["state"] == "partial"
    assert {s["id"] for s in result["unavailable_sections"]} >= {"section-5","unknown-slot","section-16"}
    assert not any(m["id"] == "unknown" for m in out["models"])
    assert not any(a["id"] in ("refresh","artifact-action") for a in out["actions"])
    assert out["models"][0]["type"] == "objective"
    validate_semantic(out)


def test_unusable_sections_fallback_honestly_and_known_empty_allowed():
    doc = only(document(), {"objective-1"})
    doc["sections"][0]["model_ref"] = "missing"
    result = compile_semantic(doc)
    assert result["fallback"] and result["unavailable_sections"]
    empty = only(document(), set())
    with pytest.raises(ContractError, match="ready presentation"):
        validate_semantic(empty)
    empty["state"] = "empty"
    assert compile_semantic(empty)["fallback"]  # reason missing
    empty["state_reason"] = "No observations recorded"
    assert validate_semantic(empty) == empty
    assert not compile_semantic(empty)["fallback"]


def test_duplicate_model_ids_fail_closed_even_if_competing_model_invalid():
    doc = document()
    doc["models"].append({"id":"mae-1","type":"nonsense"})
    with pytest.raises(ContractError):
        validate_semantic(doc)
    result = compile_semantic(doc)
    assert not result["fallback"]
    assert not any(m["id"] == "mae-1" for m in result["presentation"]["models"])
    assert "section-3" in {s["id"] for s in result["unavailable_sections"]}
    doc = document()
    doc["sections"].append(deepcopy(doc["sections"][0]))
    assert "section-1" in {s["id"] for s in compile_semantic(doc)["unavailable_sections"]}


def test_duplicate_ref_invalid_competing_declaration_cannot_choose_other_artifact():
    doc = document()
    doc["models"].append({"id":"bad-model","type":"artifact_list","items":[{"ref":"predictions-12","label":"Wrong","kind":"table","handle":"../wrong"}]})
    result = compile_semantic(doc)
    assert not result["fallback"]
    assert not any(m["id"] in ("artifact-1","mae-1","finding-1","hypothesis-1","decision-1") for m in result["presentation"]["models"])
    assert not any(a.get("target_ref") == "predictions-12" for a in result["presentation"]["actions"])


@pytest.mark.parametrize("update", [
    {"format":{"kind":"fraction"},"value":1.1},
    {"format":{"kind":"integer"},"value":0.1},
    {"format":{"kind":"count"},"value":-1},
    {"format":{"kind":"count"},"value":11,"denominator":10},
    {"denominator":120},
    {"comparison":{"status":"unknown"}},
    {"comparison":{"status":"comparable","scope":"same split"}},
    {"comparison":{"status":"comparable","protocol_id":"split"}},
    {"baseline":{"label":"control","value":None}},
    {"baseline":{"label":"control","value":None,"missing_reason":"not collected"}},
    {"unit":None},
    {"objective":{"kind":"target"}},
    {"objective":{"kind":"target","target":1,"target_range":{"min":0,"max":2}}},
    {"objective":{"kind":"target","target_range":{"min":2,"max":1}}},
    {"objective":{"kind":"maximize","target":1}},
    {"interval":{"lower":1,"upper":0,"label":"Reversed bounds"}},
    {"value":0,"missing_reason":"impossible"},
])
def test_metric_semantic_invalidities(update):
    doc = document()
    doc["models"][2].update(update)
    with pytest.raises(ContractError):
        validate_semantic(doc)
    assert not compile_semantic(doc)["fallback"]


@pytest.mark.parametrize("fmt,value,baseline,denom", [
    ("fraction",0.95,0.8,None),
    ("integer",-2,0,None),
    ("decimal",0,-0.5,None),
    ("percent",125,-20,None),  # percent change/return can exceed 100 or be negative
    ("count",3,0,120),
])
def test_valid_numeric_representation_no_implicit_conversions(fmt,value,baseline,denom):
    doc = document()
    metric = doc["models"][2]
    metric.update(format={"kind":fmt},value=value,baseline={"label":"Control","value":baseline})
    if denom is not None:
        metric["denominator"] = denom
    assert validate_semantic(doc)["models"][2] == metric


def test_unknown_legacy_values_preserve_zero_missing_baseline_and_direction():
    doc = document()
    metric = doc["models"][2]
    metric.pop("baseline")
    metric.update(value=0, unit=None, objective={"kind":"unknown"},
                  comparison={"status":"unknown","reason":"Historic metric lacks recorded scope"})
    assert validate_semantic(doc)["models"][2]["value"] == 0
    metric.update(value=None,missing_reason="not collected")
    assert compile_semantic(doc)["presentation"]["models"][2]["value"] is None


def test_series_order_and_mode_requires_comparable_ordered_axis():
    doc = document()
    series = doc["models"][4]
    series["axis"] = {"kind":"time","label":"Time"}
    for point, stamp in zip(series["series"][0]["points"],["2024-01-01T00:00:00Z","2024-01-02T04:00:00+01:00","2024-01-03T00:00:00Z"]):
        point["x"] = stamp
    doc["sections"][4]["options"] = {"mode":"line"}
    validate_semantic(doc)
    series["series"][0]["points"][1]["x"] = "2024-01-02T00:00:00"
    with pytest.raises(ContractError, match="offset"):
        validate_semantic(doc)
    series["series"][0]["points"][1]["x"] = "2024-01-02T00:00:00Z"
    series["comparison"] = {"status":"unknown","reason":"Protocol not recorded"}
    with pytest.raises(ContractError, match="comparable ordered"):
        validate_semantic(doc)
    doc["sections"][4]["options"] = {"mode":"table"}
    validate_semantic(doc)


def test_actions_cannot_target_unrelated_or_undeclared_data_or_skip_confirmation():
    doc = document()
    action = doc["actions"][1]
    action["target_ref"] = "linked-trial"
    with pytest.raises(ContractError, match="evidence/artifact"):
        validate_semantic(doc)
    action["target_ref"] = "predictions-12"
    doc["actions"].append({"id":"delete","kind":"delete_orphans","label":"Delete","resource_ref":"trial-12","availability":"available"})
    with pytest.raises(ContractError, match="confirmation"):
        validate_semantic(doc)
    doc["actions"][-1]["confirmation"] = True
    validate_semantic(doc)  # structural suggestion only; host authority is separate.
    doc["actions"][0]["target_ref"] = "predictions-12"
    with pytest.raises(ContractError, match="target reference"):
        validate_semantic(doc)


def test_form_types_and_reference_binding_and_diagnostic_ref():
    doc = document()
    form = doc["models"][16]
    form["fields"] += [
        {"id":"loops","label":"Loops","kind":"integer","value":1},
        {"id":"ratio","label":"Ratio","kind":"number","value":0.5},
        {"id":"enable","label":"Enable","kind":"boolean","value":False},
        {"id":"choice","label":"Choice","kind":"select","options":[{"label":"Option A","value":"a"}],"value":"a"},
        {"id":"raw","label":"Raw JSON","kind":"json","value":{"seed":31}},
    ]
    validate_semantic(doc)
    form["fields"][-2]["value"] = "b"
    with pytest.raises(ContractError,match="declared option"):
        validate_semantic(doc)
    form["fields"][-2]["value"] = "a"
    doc["actions"][-1]["input_ref"] = "mae-1"
    result = compile_semantic(doc)
    assert not result["fallback"]
    assert not any(m["id"] == "form-1" for m in result["presentation"]["models"])


@pytest.mark.parametrize("value", [float("nan"),float("inf"),10**100,"\ud800",{"n":None,"bad":{1:"key"}},set()])
def test_non_json_or_unsafely_representable_values_rejected(value):
    doc = document()
    doc["models"][-1]["items"][0]["value"] = value
    with pytest.raises(ContractError):
        validate_semantic(doc)
    assert compile_semantic(doc)["fallback"]


def test_bounded_input_and_nested_diagnostics_and_cyclic_python_objects():
    doc = document()
    doc["models"][-1]["items"][0]["value"] = "x" * 66000
    with pytest.raises(ContractError,match="65536"):
        validate_semantic(doc)
    result = compile_semantic(doc)
    assert not result["fallback"]  # oversized optional model isolated
    assert "section-18" in {s["id"] for s in result["unavailable_sections"]}
    doc["models"][-1]["items"][0]["value"] = "x" * (512*1024)
    assert compile_semantic(doc)["fallback"]
    doc = document()
    doc["extensions"] = {"vendor.metadata":{"note":"opaque"}}
    validate_semantic(doc)
    chain = []
    cursor = chain
    for _ in range(40):
        cursor.append([])
        cursor = cursor[0]
    doc["extensions"]["vendor.metadata"] = chain
    assert compile_semantic(doc)["fallback"]
    doc["extensions"]["vendor.metadata"] = doc
    assert compile_semantic(doc)["fallback"]


def test_progress_missing_denominator_and_status_reason():
    doc = document()
    progress = doc["models"][8]
    progress.pop("completed")
    progress.pop("total")
    validate_semantic(doc)
    progress.pop("reason")
    with pytest.raises(ContractError,match="reason"):
        validate_semantic(doc)
    progress["reason"]="Unknown number of total steps"
    doc["models"][9]["status"]="unavailable"
    doc["models"][9].pop("reason")
    with pytest.raises(ContractError,match="reason"):
        validate_semantic(doc)


def test_fraction_interval_bounds_and_fractional_count_uncertainty():
    doc = document()
    metric = doc["models"][2]
    metric.update(format={"kind":"fraction"},value=.5,baseline={"label":"Control","value":.4},
                  interval={"lower":-1,"upper":2,"label":"Invalid fractional interval"})
    with pytest.raises(ContractError, match="fraction must be"):
        validate_semantic(doc)
    metric["interval"].update(lower=.1,upper=.9)
    validate_semantic(doc)
    metric.update(format={"kind":"count"},value=4,denominator=12,
                  baseline={"label":"Control","value":6},
                  interval={"lower":2.5,"upper":5.5,"label":"Estimated count interval"})
    validate_semantic(doc)


def test_series_shared_axis_representation_not_mixed_across_peer_series():
    doc = document()
    series = doc["models"][4]
    series["axis"] = {"kind":"ordinal","label":"Ordered iteration"}
    series["series"].append({"id":"peer","label":"Peer","points":[{"x":"first","value":.4}]})
    with pytest.raises(ContractError, match="across all series"):
        validate_semantic(doc)
    series["series"][-1]["points"][0]["x"]=1
    validate_semantic(doc)
    series["axis"] = {"kind":"time","label":"Time"}
    for point, stamp in zip(series["series"][0]["points"], ["2024-01-01","2024-01-02","2024-01-03"]):
        point["x"]=stamp
    series["series"][-1]["points"][0]["x"]="2024-01-01T08:00:00Z"
    with pytest.raises(ContractError, match="across all series"):
        validate_semantic(doc)
    series["series"][-1]["points"][0]["x"]="2024-01-01"
    validate_semantic(doc)


def test_missing_value_errors_identify_applicable_remediation():
    doc = document()
    metric = doc["models"][2]
    metric["value"] = None
    with pytest.raises(ContractError, match="missing_reason.*required when value is null"):
        validate_semantic(doc)
    metric["value"] = 0
    metric["missing_reason"] = "not applicable"
    with pytest.raises(ContractError, match="missing_reason.*remove missing_reason when a measured value"):
        validate_semantic(doc)
