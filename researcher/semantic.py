"""Public v1 semantic presentation validation; standard library only.

The shipped JSON Schema supplies closed structural constraints. This module
adds semantic invariants, reference integrity and payload budgets. Nothing
here resolves a handle, invokes a provider, dispatches an action or authorizes
one. The application must bind local IDs and all capabilities to its scope.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from functools import lru_cache
from importlib.resources import files
import copy
import json
import math
import re
from typing import Any

from .contracts import ContractError
from .storage import FileStore

SEMANTIC_API = "researcher.presentation/1"
_MAX_BYTES = 512 * 1024
_MAX_VALUE_BYTES = 64 * 1024
_MAX_DEPTH = 24
_MAX_NODES = 100_000
_SAFE = 2**53 - 1


class _Invalid(ContractError):
    def __init__(self, path: str, message: str):
        self.path, self.message = path, message
        super().__init__(f"{path or '/'}: {message}")


def _fail(path, message):
    raise _Invalid(path, message)


def _at(path, key):
    # Schema keys and indices are short; cap untrusted raw JSON pointer segments
    # to avoid turning oversized/deep property names into diagnostic payloads.
    return path[:768] + "/" + str(key)[:160].replace("~", "~0").replace("/", "~1")


@lru_cache(maxsize=1)
def _schema():
    return FileStore.resource_json(files("researcher.schemas").joinpath("semantic-presentation-v1.json"))


@lru_cache(maxsize=1)
def _catalog():
    return FileStore.resource_json(files("researcher").joinpath("semantic-catalog-v1.json"))


def semantic_catalog() -> dict:
    """Discover the exact public components, intents, options and limits offline."""
    return copy.deepcopy(_catalog())


@lru_cache(maxsize=1)
def _fixtures():
    return FileStore.resource_json(files("researcher").joinpath("semantic-fixtures-v1.json"))


def semantic_fixtures() -> dict:
    """Discover detached synthetic positive and negative authoring fixtures."""
    return copy.deepcopy(_fixtures())


def _encoded_size(value, path, maximum):
    try:
        size = len(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8"))
    except (TypeError, ValueError, OverflowError, UnicodeError, RecursionError):
        _fail(path, "expected finite UTF-8 JSON")
    if size > maximum:
        _fail(path, f"encoded JSON exceeds {maximum} bytes; use a bounded scoped evidence reference")


def _bounded_json(value):
    """Check all data, including inert diagnostic/extension JSON, before use."""
    stack = [(value, "", 0)]
    count = 0
    budget = 0
    while stack:
        item, path, depth = stack.pop()
        count += 1
        budget += 1
        if budget > _MAX_BYTES:
            _fail(path, "encoded JSON exceeds presentation byte budget")
        if count > _MAX_NODES or depth > _MAX_DEPTH:
            _fail(path, "JSON nesting/item budget exceeded")
        if type(item) in (int, float):
            if not -_SAFE <= item <= _SAFE or (type(item) is float and not math.isfinite(item)):
                _fail(path, "expected finite safely representable number")
        elif isinstance(item, str):
            if len(item) > _MAX_BYTES:
                _fail(path, "string exceeds presentation byte budget")
            try:
                budget += len(item.encode("utf-8"))
            except UnicodeError:
                _fail(path, "invalid UTF-8 text")
        elif type(item) is list:
            if len(item) + count + len(stack) > _MAX_NODES:
                _fail(path, "JSON item budget exceeded")
            stack.extend((entry, _at(path, i), depth+1) for i, entry in enumerate(item))
        elif type(item) is dict:
            if len(item) + count + len(stack) > _MAX_NODES:
                _fail(path, "JSON property budget exceeded")
            for k, entry in item.items():
                if type(k) is not str or len(k) > _MAX_BYTES:
                    _fail(path, "JSON keys must be bounded strings")
                try:
                    budget += len(k.encode("utf-8"))
                    if budget > _MAX_BYTES:
                        _fail(path, "encoded JSON exceeds presentation byte budget")
                except UnicodeError:
                    _fail(path, "invalid UTF-8 property name")
                stack.append((entry, _at(path, k), depth+1))
        elif item is not None and type(item) is not bool:
            _fail(path, "expected JSON value")
    # Depth/item guard above also safely rejects cyclic Python inputs.
    _encoded_size(value, "", _MAX_BYTES)


# This deliberately implements only the keywords in the shipped owned schema;
# it is not a general-purpose validator for arbitrary user-provided schemas.
def _is_type(value, kind):
    return {
        "object": lambda: type(value) is dict,
        "array": lambda: type(value) is list,
        "string": lambda: type(value) is str,
        "boolean": lambda: type(value) is bool,
        "null": lambda: value is None,
        "number": lambda: type(value) in (int, float),
        "integer": lambda: type(value) is int or (type(value) is float and value.is_integer()),
    }[kind]()


def _shape(value, schema, path=""):
    if "$ref" in schema:
        return _shape(value, _schema()["$defs"][schema["$ref"].split("/")[-1]], path)
    if "oneOf" in schema:
        # Discriminated model alternatives get precise field errors rather than
        # 18 repetitive alternatives. Every declared type is unique in v1.
        if isinstance(value, dict) and "type" in value:
            options = [x for x in schema["oneOf"] if "$ref" in x]
            by_type = {_schema()["$defs"][x["$ref"].split("/")[-1]].get("properties", {}).get("type", {}).get("const"): x
                       for x in options}
            if by_type and None not in by_type:
                discriminator = value["type"]
                if not isinstance(discriminator, str) or discriminator not in by_type:
                    _fail(_at(path, "type"), "unknown semantic model type; use a catalog model")
                return _shape(value, by_type[discriminator], path)
        matches = 0
        for variant in schema["oneOf"]:
            try:
                _shape(value, variant, path)
                matches += 1
            except _Invalid:
                pass
        if matches != 1:
            _fail(path, "expected exactly one documented value type")
        return
    if "const" in schema and value != schema["const"]:
        _fail(path, f"expected {schema['const']}")
    if "enum" in schema and not any(type(value) is type(choice) and value == choice for choice in schema["enum"]):
        _fail(path, f"expected one of {', '.join(map(str, schema['enum']))}")
    if "type" in schema and not _is_type(value, schema["type"]):
        _fail(path, f"expected {schema['type']}")
    if isinstance(value, str):
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", _MAX_BYTES):
            _fail(path, "text length outside documented bounds")
        pattern = schema.get("pattern")
        if pattern:
            matcher = re.fullmatch if pattern.startswith("^") and pattern.endswith("$") else re.search
            if not matcher(pattern, value):
                _fail(path, "invalid string format; expected documented nonempty text or opaque identifier")
    if type(value) in (int, float):
        if not schema.get("minimum", -_SAFE) <= value <= schema.get("maximum", _SAFE):
            _fail(path, "number outside documented bounds")
    if type(value) is list:
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", _MAX_NODES):
            _fail(path, "array length outside documented bounds")
        if "items" in schema:
            for i, entry in enumerate(value):
                _shape(entry, schema["items"], _at(path, i))
    if type(value) is dict:
        if len(value) > schema.get("maxProperties", _MAX_NODES):
            _fail(path, "object property budget exceeded")
        required = schema.get("required", ())
        for k in required:
            if k not in value:
                _fail(_at(path, k), "required field missing")
        props = schema.get("properties", {})
        extra = schema.get("additionalProperties", True)
        for k, entry in value.items():
            if "propertyNames" in schema:
                _shape(k, schema["propertyNames"], path)
            if k in props:
                _shape(entry, props[k], _at(path, k))
            elif extra is False:
                # Do not repeat attacker-supplied property names or values
                # in provider diagnostics; path still locates its parent.
                _fail(path, "undeclared field; use only published schema keys")
            elif isinstance(extra, dict):
                _shape(entry, extra, _at(path, k))


def _unique(items, key, path):
    seen = set()
    for i, item in enumerate(items):
        value = item[key]
        if value in seen:
            _fail(_at(_at(path, i), key), "duplicate identifier")
        seen.add(value)
    return seen


def _missing(container, path):
    null = container["value"] is None
    if null and "missing_reason" not in container:
        _fail(_at(path, "missing_reason"), "required when value is null; explain why the measurement is missing")
    if not null and "missing_reason" in container:
        _fail(_at(path, "missing_reason"), "remove missing_reason when a measured value is present")


def _reason(data, path, states, *, status_key="status", reason_key="reason"):
    if data.get(status_key) in states and reason_key not in data:
        _fail(_at(path, reason_key), "required when status is unknown, unavailable or incomplete")


def _metric(value, definition, path):
    if value is None:
        return
    kind = definition["format"]["kind"]
    if kind == "fraction" and not 0 <= value <= 1:
        _fail(path, "fraction must be in [0,1]; use percent for already-scaled values")
    if kind in ("count", "integer") and value != int(value):
        _fail(path, f"{kind} requires an integer")
    if kind == "count" and value < 0:
        _fail(path, "count must be nonnegative")
    if "denominator" in definition and value > definition["denominator"]:
        _fail(path, "count exceeds stated denominator")


def _metric_definition(definition, path):
    if "denominator" in definition and definition["format"]["kind"] != "count":
        _fail(_at(path, "denominator"), "denominator allowed only for count format")
    objective = definition.get("objective")
    if objective:
        target = objective["kind"] == "target"
        count = sum(k in objective for k in ("target", "target_range"))
        if (target and count != 1) or (not target and count):
            _fail(_at(path, "objective"), "target needs exactly one target or target_range; other directions must omit target")
        if "target_range" in objective:
            rng = objective["target_range"]
            if rng["min"] > rng["max"]:
                _fail(_at(_at(path, "objective"), "target_range"), "minimum exceeds maximum")
            _metric(rng["min"], definition, path)
            _metric(rng["max"], definition, path)
        elif "target" in objective:
            _metric(objective["target"], definition, path)


def _comparison(data, path):
    if data["status"] == "comparable":
        if not data.get("protocol_id") or not data.get("scope"):
            _fail(path, "comparable observations require protocol_id and scope")
    elif not data.get("reason"):
        _fail(_at(path, "reason"), "non-comparable observations require a reason")


def _date(s, path):
    """A timestamp must carry a timezone; an explicit date-only is allowed."""
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return datetime.fromisoformat(s)
        stamp = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if stamp.tzinfo is None or stamp.utcoffset() is None:
            _fail(path, "timestamp must carry an offset or Z")
        return stamp
    except ValueError as exc:
        if isinstance(exc, _Invalid):
            raise
        _fail(path, "expected ISO date or timezone-aware timestamp")


def _model_rules(model, path):
    typ = model["type"]
    if typ == "metric_comparison":
        _metric_definition(model, path)
        _missing(model, path)
        _metric(model["value"], model, _at(path, "value"))
        _comparison(model["comparison"], _at(path, "comparison"))
        baseline = model.get("baseline")
        if baseline is not None:
            _missing(baseline, _at(path, "baseline"))
            _metric(baseline["value"], model, _at(_at(path, "baseline"), "value"))
        if model["comparison"]["status"] == "comparable":
            if model["unit"] is None or model["value"] is None or baseline is None or baseline["value"] is None:
                _fail(path, "comparable metric requires unit, measured value and measured baseline")
        if "interval" in model:
            interval = model["interval"]
            if model["value"] is None or interval["lower"] > interval["upper"]:
                _fail(_at(path, "interval"), "ordered interval bounds require a measured value")
            # Intervals for integer/count estimates can have fractional
            # uncertainty bounds. A declared fraction, however, has the same
            # explicit [0, 1] scale for both value and uncertainty.
            if model["format"]["kind"] == "fraction":
                for bound in ("lower", "upper"):
                    _metric(interval[bound], model, _at(_at(path, "interval"), bound))
    elif typ == "comparison_table":
        _comparison(model["comparison"], _at(path, "comparison"))
        columns = model["columns"]
        col_ids = _unique(columns, "id", _at(path, "columns"))
        by_col = {col["id"]: col for col in columns}
        for i, col in enumerate(columns):
            _metric_definition(col, _at(_at(path, "columns"), i))
            if model["comparison"]["status"] == "comparable" and col["unit"] is None:
                _fail(_at(_at(path, "columns"), i), "comparable column requires a known unit")
        _unique(model["rows"], "id", _at(path, "rows"))
        for i, row in enumerate(model["rows"]):
            rp = _at(_at(path, "rows"), i)
            if _unique(row["values"], "column_id", _at(rp, "values")) != col_ids:
                _fail(_at(rp, "values"), "supply one explicit value or missing value for each column")
            for j, cell in enumerate(row["values"]):
                cp = _at(_at(rp, "values"), j)
                _missing(cell, cp)
                _metric(cell["value"], by_col[cell["column_id"]], _at(cp, "value"))
    elif typ == "series":
        _comparison(model["comparison"], _at(path, "comparison"))
        _metric_definition(model, path)
        if model["comparison"]["status"] == "comparable" and model["unit"] is None:
            _fail(_at(path, "unit"), "comparable series requires a known unit")
        axis = model["axis"]["kind"]
        _unique(model["series"], "id", _at(path, "series"))
        representation = None
        for i, series in enumerate(model["series"]):
            seen, previous = set(), None
            for j, point in enumerate(series["points"]):
                pp = _at(_at(_at(_at(path, "series"), i), "points"), j)
                _missing(point, pp)
                _metric(point["value"], model, _at(pp, "value"))
                x = point["x"]
                if axis == "numeric" and type(x) not in (int, float):
                    _fail(_at(pp, "x"), "numeric axis requires numbers")
                if axis in ("time", "category") and not isinstance(x, str):
                    _fail(_at(pp, "x"), "time/category axis requires text")
                if axis == "time":
                    x = _date(x, _at(pp, "x"))
                    current_type = "time-aware" if x.tzinfo else "date"
                else:
                    current_type = "numeric" if type(x) in (int, float) else "text"
                if representation is not None and current_type != representation:
                    _fail(_at(pp, "x"), "axis representation must be consistent across all series")
                representation = current_type
                if x in seen:
                    _fail(_at(pp, "x"), "duplicate x value")
                if previous is not None and (axis in ("time", "numeric") or (axis == "ordinal" and current_type == "numeric")) and x <= previous:
                    _fail(_at(pp, "x"), "ordered axis values must be strictly increasing")
                seen.add(x)
                previous = x
    elif typ == "graph":
        nodes = _unique(model["nodes"], "id", _at(path, "nodes"))
        _unique(model["edges"], "id", _at(path, "edges"))
        for i, edge in enumerate(model["edges"]):
            if edge["source"] not in nodes or edge["target"] not in nodes:
                _fail(_at(_at(path, "edges"), i), "edge endpoints must name declared nodes")
    elif typ == "matrix":
        _unique(model["rows"], "id", _at(path, "rows"))
        _unique(model["columns"], "id", _at(path, "columns"))
        values = model["values"]
        if len(values) != len(model["rows"]) or any(len(row) != len(model["columns"]) for row in values):
            _fail(_at(path, "values"), "matrix dimensions must match row and column labels")
        if any(x is None for row in values for x in row) and not model.get("missing_reason"):
            _fail(_at(path, "missing_reason"), "null matrix entries need a missing-data reason")
    elif typ == "timeline":
        _unique(model["events"], "id", _at(path, "events"))
        for i, event in enumerate(model["events"]):
            ep = _at(_at(path, "events"), i)
            if event.get("time"):
                _date(event["time"], _at(ep, "time"))
            if not event["observed"] and event["status"] not in ("proposed", "pending", "unknown", "indeterminate", "unavailable"):
                _fail(ep, "unobserved events must not claim actual execution, success or failure")
    elif typ == "progress":
        has_completed, has_total = "completed" in model, "total" in model
        if has_completed != has_total:
            _fail(path, "progress counts must provide both completed and total")
        if has_total:
            if model["completed"] > model["total"]:
                _fail(path, "completed exceeds total")
            if model["status"] == "completed" and model["completed"] != model["total"]:
                _fail(path, "completed progress must match total; use partial status")
        else:
            _reason(model, path, {model["status"]})
        if model.get("updated_at"):
            _date(model["updated_at"], _at(path, "updated_at"))
    elif typ == "status":
        _reason(model, path, {"unknown", "unavailable", "stale", "error"})
        if model.get("updated_at"):
            _date(model["updated_at"], _at(path, "updated_at"))
    elif typ in ("finding", "hypothesis"):
        if model["status"] in ("supported", "contradicted", "verified") and not model.get("evidence_refs"):
            _fail(_at(path, "evidence_refs"), "supported/contradicted/verified claims need supporting references")
    elif typ == "decision":
        if model["status"] == "executed" and not model.get("evidence_refs"):
            _fail(_at(path, "evidence_refs"), "executed decision needs supporting references")
    elif typ in ("artifact_list", "evidence_list", "resource_list"):
        _unique(model["items"], "ref", _at(path, "items"))
        if typ != "resource_list":
            for i, item in enumerate(model["items"]):
                _reason(item, _at(_at(path, "items"), i), {"unknown", "unavailable", "expired", "pending"}, status_key="availability")
    elif typ == "form":
        _unique(model["fields"], "id", _at(path, "fields"))
        for i, field in enumerate(model["fields"]):
            fp = _at(_at(path, "fields"), i)
            kind = field["kind"]
            if kind == "select":
                if not field.get("options"):
                    _fail(_at(fp, "options"), "select needs explicit options")
                options = _unique(field["options"], "value", _at(fp, "options"))
            else:
                if "options" in field:
                    _fail(_at(fp, "options"), "only select fields support options")
                options = set()
            v = field.get("value")
            if v is None:
                continue
            if kind in ("text", "textarea") and not isinstance(v, str):
                _fail(_at(fp, "value"), "text field default must be text")
            if kind == "integer" and not _is_type(v, "integer"):
                _fail(_at(fp, "value"), "integer field default must be integral")
            if kind == "number" and not _is_type(v, "number"):
                _fail(_at(fp, "value"), "number field default must be numeric")
            if kind == "boolean" and type(v) is not bool:
                _fail(_at(fp, "value"), "boolean field default must be boolean")
            if kind == "select" and (not isinstance(v, str) or v not in options):
                _fail(_at(fp, "value"), "select default must name a declared option")
            _encoded_size(v, _at(fp, "value"), _MAX_VALUE_BYTES)
    elif typ == "diagnostics":
        for i, item in enumerate(model["items"]):
            ip = _at(_at(path, "items"), i)
            if ("value" in item) == ("ref" in item):
                _fail(ip, "provide exactly one inert value or declared evidence reference")
            if "value" in item:
                _encoded_size(item["value"], _at(ip, "value"), _MAX_VALUE_BYTES)


def _action_rules(action, path, resource_id):
    if action["resource_ref"] != resource_id:
        _fail(_at(path, "resource_ref"), "action must target the current resource")
    if (action["availability"] == "disabled") != ("disabled_reason" in action):
        _fail(path, "disabled actions require a reason; available actions must omit disabled_reason")
    definition = next(a for a in _catalog()["actions"] if a["kind"] == action["kind"])
    if definition["confirmation_required"] and action.get("confirmation") is not True:
        _fail(_at(path, "confirmation"), "this destructive action requires explicit confirmation")
    if ("target_ref" in action) != definition["target_required"]:
        _fail(_at(path, "target_ref"), "target reference is required only for registered target actions")
    if ("input_ref" in action) != definition["input_required"]:
        _fail(_at(path, "input_ref"), "form reference is required only for registered input actions")


def _section_rules(section, path):
    if section["priority"] == "primary" and section["disclosure"] != "default":
        _fail(_at(path, "disclosure"), "primary sections must be visible by default")
    definition = next(c for c in _catalog()["components"] if c["intent"] == section["intent"])
    if section.get("options", {}).get("mode", "auto") not in definition["modes"]:
        _fail(_at(_at(path, "options"), "mode"), "mode is not supported for this semantic intent")


def _root_rules(doc, resource_id, view, resource_kind):
    for field, actual, expected in (
        ("/resource/id", doc["resource"]["id"], resource_id),
        ("/resource/kind", doc["resource"]["kind"], resource_kind),
        ("/view", doc["view"], view),
    ):
        if expected is not None and actual != expected:
            _fail(field, "declaration does not match the requested resource or view")
    _reason(doc, "", set(_catalog()["states"]) - {"ready"}, status_key="state", reason_key="state_reason")


def _ref_lists(model, path):
    """Visit documented reference fields only; never reflect into raw diagnostics."""
    yield model, path
    typ = model["type"]
    if typ == "comparison_table":
        for i, row in enumerate(model["rows"]):
            rp = _at(_at(path, "rows"), i)
            yield row, rp
            for j, cell in enumerate(row["values"]):
                yield cell, _at(_at(rp, "values"), j)
    elif typ == "series":
        for i, series in enumerate(model["series"]):
            for j, point in enumerate(series["points"]):
                yield point, _at(_at(_at(_at(path, "series"), i), "points"), j)
    elif typ == "graph":
        for key in ("nodes", "edges"):
            for i, item in enumerate(model[key]):
                yield item, _at(_at(path, key), i)


def _item_index(models):
    return {item["ref"]: mod["type"]
            for mod in models.values() if mod["type"] in ("evidence_list", "artifact_list", "resource_list")
            for item in mod["items"]}


def _ref_rules(model, path, refs, actions):
    for owner, where in _ref_lists(model, path):
        ids = owner.get("evidence_refs", [])
        if len(set(ids)) != len(ids):
            _fail(_at(where, "evidence_refs"), "duplicate evidence reference")
        if any(refs.get(ref) not in ("evidence_list", "artifact_list") for ref in ids):
            _fail(_at(where, "evidence_refs"), "evidence references must name declared evidence/artifact items in this view")
    typ = model["type"]
    if typ == "timeline":
        for i, event in enumerate(model["events"]):
            if "ref" in event and event["ref"] not in refs:
                _fail(_at(_at(_at(path, "events"), i), "ref"), "event reference must name a declared item in this view")
    elif typ == "intervention":
        ids = model.get("action_refs", [])
        if len(set(ids)) != len(ids) or any(ref not in actions for ref in ids):
            _fail(_at(path, "action_refs"), "action reference must name a unique declared action")
    elif typ == "form":
        action = actions.get(model["action_ref"])
        if not action or action.get("input_ref") != model["id"]:
            _fail(_at(path, "action_ref"), "form and action must refer to each other")
    elif typ == "diagnostics":
        for i, item in enumerate(model["items"]):
            if "ref" in item and item["ref"] not in refs:
                _fail(_at(_at(_at(path, "items"), i), "ref"), "diagnostic reference must name a declared item")


def _action_refs(action, path, models, refs):
    if "input_ref" in action:
        form = models.get(action["input_ref"])
        if not form or form["type"] != "form" or form["action_ref"] != action["id"]:
            _fail(_at(path, "input_ref"), "input_ref must name a form bound to this action")
    if "target_ref" in action:
        target = refs.get(action["target_ref"])
        if not target:
            _fail(_at(path, "target_ref"), "target must name a declared item")
        if action["kind"] in ("open_artifact", "download_artifact") and target not in ("artifact_list", "evidence_list"):
            _fail(_at(path, "target_ref"), "artifact action requires a declared evidence/artifact item")
        if action["kind"] == "open_resource" and target != "resource_list":
            _fail(_at(path, "target_ref"), "resource action requires a declared resource item")


def _section_ref(section, path, models):
    model = models.get(section["model_ref"])
    expected = next(c["model"] for c in _catalog()["components"] if c["intent"] == section["intent"])
    if not model or model["type"] != expected:
        _fail(_at(path, "model_ref"), "section requires a declared model of the compatible catalog type")
    if expected == "series" and section.get("options", {}).get("mode") == "line":
        if model["comparison"]["status"] != "comparable" or model["axis"]["kind"] == "category":
            _fail(_at(_at(path, "options"), "mode"), "line visualization requires comparable ordered observations; use a table")


def _check_item_duplicates(models, path_by_model):
    owners = {}
    for model in models.values():
        if model["type"] in ("evidence_list", "artifact_list", "resource_list"):
            for item in model["items"]:
                owners.setdefault(item["ref"], []).append(model["id"])
    duplicates = {mid for members in owners.values() if len(members) > 1 for mid in members}
    return {mid: _Invalid(path_by_model[mid], "duplicate item reference across models; use stable unique scoped refs") for mid in sorted(duplicates)}


def validate_semantic(document: Any, *, resource_id: str | None = None, view: str | None = None,
                      resource_kind: str | None = None) -> dict:
    """Strictly validate a declaration. Returns it unchanged; raises ContractError.

    Expected resource/view identity, when supplied, must be the requested raw
    local key and declared kind, not a guessed or display-label identity.
    Validation establishes shape/reference/semantic consistency, not truth,
    effect authority, or verification of a provider's scientific claims.
    """
    _bounded_json(document)
    _shape(document, _schema())
    _root_rules(document, resource_id, view, resource_kind)
    for key in ("models", "sections", "actions"):
        _unique(document[key], "id", "/" + key)
    models = {m["id"]: m for m in document["models"]}
    actions = {a["id"]: a for a in document["actions"]}
    paths = {m["id"]: f"/models/{i}" for i, m in enumerate(document["models"])}
    for model in models.values():
        _model_rules(model, paths[model["id"]])
    duplicates = _check_item_duplicates(models, paths)
    if duplicates:
        raise next(iter(duplicates.values()))
    refs = _item_index(models)
    for i, action in enumerate(document["actions"]):
        path = f"/actions/{i}"
        _action_rules(action, path, document["resource"]["id"])
        _action_refs(action, path, models, refs)
    for model in models.values():
        _ref_rules(model, paths[model["id"]], refs, actions)
    for i, section in enumerate(document["sections"]):
        path = f"/sections/{i}"
        _section_rules(section, path)
        _section_ref(section, path, models)
    if document["state"] == "ready" and not document["sections"]:
        _fail("/sections", "ready presentation must have a usable section")
    return document


def compile_semantic(document: Any, *, resource_id: str | None = None, view: str | None = None,
                     resource_kind: str | None = None) -> dict:
    """Validate a runtime declaration, localizing malformed optional sections.

    Invalid root, request identity, version, JSON or bounds -> fallback=True.
    Bad models/actions/sections and dependent references are removed; healthy
    siblings are preserved without inventing data. The resulting declaration
    is strict-valid if non-null. This pure function never executes actions.
    """
    issues, unavailable = [], []

    def report(err):
        issues.append({"path": err.path or "/", "message": err.message})

    def result(presentation=None):
        return {"presentation": presentation, "issues": issues,
                "unavailable_sections": unavailable, "fallback": presentation is None}

    try:
        _bounded_json(document)
        if type(document) is not dict:
            _fail("", "expected declaration object")
        # Validate root separately but enforce original collection shape/limits
        # before inspecting optional elements.
        collections = {}
        for key in ("models", "sections", "actions"):
            prop = _schema()["properties"][key]
            value = document.get(key)
            _shape(value, {k: v for k, v in prop.items() if k != "items"}, "/" + key)
            collections[key] = value
        base = {**document, "models": [], "sections": [], "actions": []}
        _shape(base, _schema())
        _root_rules(base, resource_id, view, resource_kind)
    except _Invalid as err:
        report(err)
        return result()

    def local_items(collection, schema_name, rules):
        values = {}
        paths = {}
        rejected = set()
        # Identify collisions even if one declaration is invalid; an ambiguous
        # stable identifier cannot select an arbitrary first/last definition.
        raw_ids = [v["id"] for v in collections[collection] if isinstance(v, dict) and isinstance(v.get("id"), str)]
        duplicates = {ident for ident, count in Counter(raw_ids).items() if count > 1}
        for i, entry in enumerate(collections[collection]):
            path = f"/{collection}/{i}"
            try:
                _shape(entry, _schema()["$defs"][schema_name], path)
                if entry["id"] in duplicates:
                    _fail(_at(path, "id"), "duplicate identifier; all ambiguous declarations omitted")
                rules(entry, path)
                values[entry["id"]] = entry
                paths[entry["id"]] = path
            except _Invalid as err:
                report(err)
                if collection == "sections":
                    ident = entry.get("id") if isinstance(entry, dict) else None
                    # Invalid IDs are not exposed as DOM/action identifiers.
                    try:
                        _shape(ident, _schema()["$defs"]["id"], path)
                    except _Invalid:
                        ident = None
                    if ident not in rejected:
                        unavailable.append({"id": ident, "reason": err.message})
                        rejected.add(ident)
        return values, paths

    models, mp = local_items("models", "model", _model_rules)
    actions, ap = local_items("actions", "action", lambda a, p: _action_rules(a, p, base["resource"]["id"]))
    sections, sp = local_items("sections", "section", _section_rules)
    raw_refs = {}
    for m in collections["models"]:
        if (isinstance(m, dict) and m.get("type") in ("evidence_list", "artifact_list", "resource_list")
                and isinstance(m.get("id"), str) and isinstance(m.get("items"), list)):
            for item in m["items"]:
                if isinstance(item, dict) and isinstance(item.get("ref"), str):
                    raw_refs.setdefault(item["ref"], []).append(m["id"])
    duplicate_owners = {mid for owners in raw_refs.values() if len(owners) > 1 for mid in owners}
    for mid in list(models):
        if mid in duplicate_owners:
            report(_Invalid(mp[mid], "duplicate item reference across declarations; ambiguous references omitted"))
            del models[mid]

    # Remove invalid reference chains until stable. Bounded by collection sizes;
    # never repair/guess identity or substitute data from another resource.
    while True:
        removed = 0
        refs = _item_index(models)
        for aid, action in list(actions.items()):
            try:
                _action_refs(action, ap[aid], models, refs)
            except _Invalid as err:
                report(err)
                del actions[aid]
                removed += 1
        for mid, model in list(models.items()):
            try:
                _ref_rules(model, mp[mid], refs, actions)
            except _Invalid as err:
                report(err)
                del models[mid]
                removed += 1
        if not removed:
            break
    for sid, section in list(sections.items()):
        try:
            _section_ref(section, sp[sid], models)
        except _Invalid as err:
            report(err)
            unavailable.append({"id": sid, "reason": err.message})
            del sections[sid]
    if collections["sections"] and not sections:
        report(_Invalid("/sections", "no valid sections remain; use the original evidence view"))
        return result()
    base.update(models=list(models.values()), sections=list(sections.values()), actions=list(actions.values()))
    if issues and base["state"] == "ready":
        base.update(state="partial", state_reason="Some declared presentation sections or capabilities are unavailable.")
    try:
        validate_semantic(base, resource_id=resource_id, view=view, resource_kind=resource_kind)
    except _Invalid as err:
        report(err)
        return result()
    # A clean copy prevents consumers from mutating the returned provider input.
    return result(copy.deepcopy(base))
