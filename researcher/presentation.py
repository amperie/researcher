"""Opt-in validation for the existing v1 Explorer evidence contract.

This is presentation data, not a component registry or permission to mutate
application state. Legacy providers remain permissive unless they opt in.
"""
import json
import math
import re
from typing import Any
from .contracts import ContractError, ProviderError

VIEW_API = "researcher/view/1"
PHASES = ("research", "ideas", "design", "build", "validate", "experiment", "evaluate", "director", "other")
_HINT_KEYS = {"phase", "title", "guide", "format", "unit", "columns", "trend", "settings"}
_VIEW_KEYS = {"profile", "title", "summary", "metrics", "presentation", "total", "files"}
_MAX_INLINE = 128 * 1024
_MAX_VIEW = 256 * 1024


class ProviderOutputError(ProviderError):
    """A provider responded but its opt-in result contract was invalid."""
    uncertain = True


def _object(value, path, allowed):
    if not isinstance(value, dict):
        raise ContractError(f"{path}: expected object")
    invalid = set(value) - allowed
    if invalid:
        raise ContractError(f"{path}: undeclared keys {sorted(map(str, invalid))}")
    return value


def _text(value, path, limit=1024):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ContractError(f"{path}: expected nonempty string, max {limit} characters")


def _finite(value):
    # JSON integers beyond JS safe magnitude are finite but not exact.
    return type(value) in (int, float) and -2**53+1 <= value <= 2**53-1 and (type(value) is int or math.isfinite(value))


def _size(value, path, maximum):
    try:
        size = len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    except (TypeError, ValueError, UnicodeError, RecursionError) as exc:
        raise ContractError(f"{path}: expected finite JSON") from exc
    if size > maximum:
        raise ContractError(f"{path}: encoded payload exceeds {maximum} bytes; return an artifact handle instead")


def validate_presentation(hints: Any, *, metrics=None) -> dict:
    """Validate version-1 hint fields supported by the unchanged Explorer."""
    hints = _object(hints, "presentation", _HINT_KEYS)
    if "phase" in hints and hints["phase"] not in PHASES:
        raise ContractError("presentation.phase: use a documented workflow phase")
    if "format" in hints and hints["format"] != "ratio":
        raise ContractError("presentation.format: only ratio is supported; omit for raw values")
    if "trend" in hints and type(hints["trend"]) is not bool:
        raise ContractError("presentation.trend: expected boolean")
    for field, limit in (("title",256),("guide",2048),("unit",32),("settings",256)):
        if field in hints:
            _text(hints[field], f"presentation.{field}", limit)
    cols = hints.get("columns", {})
    if not isinstance(cols, dict) or len(cols) > 100:
        raise ContractError("presentation.columns: expected object, max 100 items")
    for key, col in cols.items():
        _text(key, "presentation.columns key", 160)
        if metrics is not None and key not in metrics:
            raise ContractError(f"presentation.columns.{key}: no matching metric")
        _object(col, f"presentation.columns.{key}", {"label", "description", "series", "file"})
        for name, value in col.items():
            _text(value, f"presentation.columns.{key}.{name}", 2048 if name=="description" else 160)
    if metrics is not None:
        series = [cols.get(key,{}).get("series",key) for key in metrics]
        if len(set(series)) != len(series):
            raise ContractError("presentation.columns: series IDs must be unique within the view")
    return hints


def validate_view(view: Any) -> dict:
    """Check a transient _view or equivalent step view for a new provider."""
    view = _object(view, "_view", _VIEW_KEYS)
    for name, limit in (("profile",160),("title",256),("summary",4096)):
        if name in view:
            _text(view[name], f"_view.{name}", limit)
    metrics = view.get("metrics", {})
    if not isinstance(metrics, dict) or len(metrics)>100:
        raise ContractError("_view.metrics: expected object, max 100 items")
    for key, value in metrics.items():
        _text(key, "_view.metrics key", 160)
        if not _finite(value):
            raise ContractError(f"_view.metrics.{key}: expected finite, safely representable number")
    total = view.get("total")
    if "total" in view and (not _finite(total) or total<=0):
        raise ContractError("_view.total: expected positive number")
    hints = validate_presentation(view.get("presentation", {}), metrics=metrics)
    if total is not None and any(not 0<=v<=total for v in metrics.values()):
        raise ContractError("_view.metrics: count metrics must be between zero and total")
    if hints.get("format")=="ratio" and (total is not None or any(not 0<=v<=1 for v in metrics.values())):
        raise ContractError("_view.presentation.format: ratios require metrics in [0,1] and no total")
    files = view.get("files", [])
    if not isinstance(files, list) or len(files)>40:
        raise ContractError("_view.files: expected array, max 40 entries")
    names=set()
    for i, file in enumerate(files):
        path=f"_view.files[{i}]"
        _object(file,path,{"name","description","kind","value","handle"})
        _text(file.get("name"),path+".name",160)
        if file["name"] in names:
            raise ContractError(f"{path}.name: duplicate artifact name")
        names.add(file["name"])
        if ("value" in file)==("handle" in file):
            raise ContractError(f"{path}: provide exactly one of value or handle")
        if "description" in file:
            _text(file["description"],path+".description",1024)
        if "kind" in file and file["kind"] not in ("predictions","json"):
            raise ContractError(f"{path}.kind: expected predictions or json")
        if "handle" in file:
            _text(file["handle"],path+".handle",256)
            if file["handle"] in (".", "..") or not re.fullmatch(r"[A-Za-z0-9_.-]+",file["handle"]):
                raise ContractError(f"{path}.handle: use a provider-owned opaque ID, not a path")
        else:
            _size(file["value"],path+".value",_MAX_INLINE)
            if file.get("kind") == "predictions":
                _validate_predictions(file["value"], path + ".value")
    for key, col in hints.get("columns", {}).items():
        if "file" in col and col["file"] not in names:
            raise ContractError(f"presentation.columns.{key}.file: no matching artifact name")
    _size(view,"_view",_MAX_VIEW)
    return view


def _validate_predictions(value, path):
    if not isinstance(value,list):
        raise ContractError(f"{path}: predictions require an array")
    for i, row in enumerate(value):
        at = f"{path}[{i}]"
        _object(row, at, {"id", "question", "expected", "generated", "correct", "text"})
        if type(row.get("id")) not in (str, int) or not str(row["id"]).strip():
            raise ContractError(f"{at}.id: expected string or integer")
        if type(row.get("correct")) is not bool:
            raise ContractError(f"{at}.correct: expected boolean")
        if any(key in row and row[key] is not None and not isinstance(row[key], str)
               for key in ("question", "expected", "generated", "text")):
            raise ContractError(f"{at}: prediction text fields must be strings or null")


def legacy_view(view):
    """Read-only tolerant projection; leave historical journal records untouched."""
    if not isinstance(view, dict):
        return {}
    result = dict(view)
    for key in ("title", "summary"):
        if key in result and not isinstance(result[key], str):
            result.pop(key)
    if not isinstance(result.get("metrics"), dict):
        result.pop("metrics", None)
    else:
        result["metrics"] = {k:v for k,v in result["metrics"].items()
                             if type(v) in (int, float) and (type(v) is int or math.isfinite(v))}
    if not isinstance(result.get("presentation"), dict):
        result.pop("presentation", None)
    else:
        hints = dict(result["presentation"])
        if "columns" in hints:
            columns = hints["columns"]
            hints["columns"] = {k:v for k,v in columns.items() if isinstance(v,dict)} if isinstance(columns, dict) else {}
        result["presentation"] = hints
    if "total" in result and not _finite(result["total"]):
        result.pop("total")
    files = result.get("files")
    if isinstance(files,list):
        result["files"] = [f for f in files if isinstance(f,dict)]
    else:
        result.pop("files",None)
    return result


def _validate_explorer_detail(result):
    if not isinstance(result, dict):
        raise ContractError("explorer.detail: expected object")
    for field in ("title", "profile"):
        _text(result.get(field), "explorer.detail." + field, 256)
    projection = result.get("projection")
    if projection == "history":
        snapshots = result.get("snapshots")
        if not isinstance(snapshots, list) or not snapshots:
            raise ContractError("explorer.detail.snapshots: expected nonempty array")
        for i, snapshot in enumerate(snapshots):
            if (not isinstance(snapshot, dict) or not isinstance(snapshot.get("state"), dict)
                    or not isinstance(snapshot.get("writes"), list)
                    or not all(isinstance(x, str) for x in snapshot["writes"])
                    or not isinstance(snapshot.get("stage"), str)
                    or not isinstance(snapshot.get("date"), str)):
                raise ContractError(f"explorer.detail.snapshots[{i}]: expected state, writes, stage and date")
        return
    if projection == "execution":
        job, events = result.get("job"), result.get("events")
        if (not isinstance(job, dict) or not isinstance(events, list)
                or not isinstance(job.get("stages"), list) or not isinstance(job.get("results"), dict)
                or not isinstance(job.get("request"), dict)
                or "host" not in job or (job["host"] is not None and not isinstance(job["host"], str))
                or any(not isinstance(job.get(k), str) for k in ("id", "state", "stage"))
                or not all(isinstance(k, str) for k in job["stages"])
                or not all(isinstance(job["request"].get(k), str) for k in ("task", "request_id"))):
            raise ContractError("explorer.detail: invalid execution projection")
        for data in job["results"].values():
            if not isinstance(data, dict):
                raise ContractError("explorer.detail.job.results: expected stage objects")
            validate_view({k:data[k] for k in _VIEW_KEYS if k in data})
        for event in events:
            if (not isinstance(event, dict) or not _finite(event.get("at"))
                    or not -62135596800 <= event["at"] < 253402300800
                    or not all(isinstance(event.get(k), str) for k in ("message","stage"))):
                raise ContractError("explorer.detail.events: invalid execution event")
        return
    if projection is not None:
        raise ContractError("explorer.detail.projection: unknown projection")
    loops = result.get("loops")
    if not isinstance(loops, list):
        raise ContractError("explorer.detail.loops: expected array")
    for i,loop in enumerate(loops):
        if not isinstance(loop,dict) or not isinstance(loop.get("steps"),list):
            raise ContractError(f"explorer.detail.loops[{i}].steps: expected array")
        _text(loop.get("title"), f"explorer.detail.loops[{i}].title", 256)
        for j,step in enumerate(loop["steps"]):
            at = f"explorer.detail.loops[{i}].steps[{j}]"
            if not isinstance(step,dict):
                raise ContractError(f"{at}: expected object")
            for key in ("title", "stage", "status"):
                _text(step.get(key), at + "." + key, 256)
            for key in ("state", "output", "groups"):
                if key in step and not isinstance(step[key], dict):
                    raise ContractError(f"{at}.{key}: expected object")
            validate_view({k:step[k] for k in _VIEW_KEYS if k in step})


def validate_reply(method, result):
    """Validate presentation and its containing public opt-in method shapes."""
    try:
        if isinstance(result,dict) and "_view" in result:
            validate_view(result["_view"])
        if method=="execution.result":
            if not isinstance(result,dict):
                raise ContractError("execution.result: expected object")
            validate_view({k:result[k] for k in _VIEW_KEYS if k in result})
        if method=="explorer.detail":
            _validate_explorer_detail(result)
        return result
    except ContractError as exc:
        raise ProviderOutputError(f"{method}: {exc}") from exc
