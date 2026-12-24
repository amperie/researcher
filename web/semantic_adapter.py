"""Pure, bounded compatibility mapping for existing Explorer detail payloads.

No I/O, provider calls, storage lookups, inferred metric direction/comparability
or new application actions. The legacy detail endpoints remain authoritative.
Only genuine inline JSON or an existing provider handle is resolvable through
the returned opaque handle map; filenames, record URIs and paths are not.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
import json
import math
import re
from typing import Any


API = "researcher.presentation/1"
VIEWS = frozenset(("overview", "workflow", "evidence", "diagnostics"))
SOURCES = frozenset(("provider", "history", "journal", "execution", "archive", "record"))
KINDS = frozenset(("campaign", "run", "trial", "study", "execution", "archive", "record",
                   "stage", "plan", "artifact", "system", "device", "collection"))
LIFECYCLE = frozenset(("queued", "running", "cancelling", "completed", "succeeded",
                       "failed", "blocked", "stopped", "cancelled", "pending", "recorded",
                       "partial", "unknown", "unavailable", "online", "offline", "stale",
                       "ready", "empty", "loading", "error", "verified", "proposed",
                       "reviewed", "indeterminate"))
SAFE_ID = re.compile(r"(?!\.{1,2}$)[A-Za-z0-9_.:~-]{1,160}\Z")

MAX_MODELS = 90
MAX_ITEMS = 200
MAX_INLINE = 128 * 1024
MAX_INLINE_TOTAL = 512 * 1024
MAX_MODEL_BYTES = 450 * 1024  # leave room for envelope/sections under 512 KiB
MISSING = object()


@dataclass(frozen=True)
class LegacyPresentation:
    envelope: dict[str, Any]
    artifacts: dict[str, dict[str, Any]]
    # Opaque refs are lookup keys, not URLs or reconstructed indices. The
    # host may use this additional internal map for exact stage navigation.
    selections: dict[str, dict[str, int]]
    resource_links: dict[str, dict[str, str]]


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _array(value):
    return value if isinstance(value, (list, tuple)) else ()


def _canonical(value):
    # Inputs are already data from a legacy JSON detail read. default=str
    # preserves a deterministic fingerprint for historic datetime objects;
    # nonfinite numerics never become new displayed metric values.
    return json.dumps(value, sort_keys=True, ensure_ascii=True, default=str,
                      separators=(",", ":")).encode("utf-8")


def _digest(*parts):
    return sha256(_canonical(parts)).hexdigest()


def _id(prefix, *parts):
    return prefix + "-" + _digest(*parts)[:32]


def _legacy_handle(value):
    # Preserve valid existing URL-encoded legacy segments (including Unicode
    # and spaces). The public semantic handle remains our ASCII opaque ref.
    return (isinstance(value,str) and 0<len(value)<=512 and value not in (".","..")
            and not any(c in value for c in ("/","\\"))
            and not any(ord(c)<32 or ord(c)==127 for c in value))


def _finite(value):
    return type(value) in (int, float) and -2**53+1 <= value <= 2**53-1 and (
        type(value) is int or math.isfinite(value))


def _text(value, fallback="", limit=4096):
    if not isinstance(value, str) or not value.strip():
        return fallback
    value = value.strip().encode("utf-8",errors="replace").decode("utf-8")
    return value if len(value) <= limit else value[:limit-1] + "…"


def _label(value, fallback="Recorded evidence"):
    return _text(value, fallback, 256)


def _humanize(value):
    return str(value).replace("_", " ").strip().capitalize()


def _date_text(value):
    value = _text(value, limit=80)
    if not value:
        return None
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            date.fromisoformat(value)
        elif datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo is None:
            return None
    except ValueError:
        return None
    return value


def _display_safe(value, depth=0):
    if depth>20:
        return False
    if type(value) in (int,float):
        return _finite(value)
    if isinstance(value,str):
        try:value.encode("utf-8")
        except UnicodeError:return False
        return True
    if isinstance(value,list):
        return all(_display_safe(item,depth+1) for item in value)
    if isinstance(value,dict):
        return all(_display_safe(key,depth+1) and _display_safe(item,depth+1) for key,item in value.items())
    return value is None or type(value) is bool


def _status(value, *, archival=False):
    if isinstance(value, str) and value in LIFECYCLE:
        return value
    return "recorded" if archival and not value else "unknown"


def _copy_json(value, maximum):
    try:
        data = json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
        if len(data.encode("utf-8")) > maximum:
            return MISSING, 0
        return json.loads(data), len(data.encode("utf-8"))
    except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError):
        return MISSING, 0


class _Builder:
    def __init__(self, resource_id, scope_id, source, view, detail, title, kind):
        self.resource_id = resource_id
        self.scope_id = scope_id
        self.source = source
        self.view = view
        self.revision = "rev-" + _digest(detail)
        self.title = _label(title, "Saved run")
        self.kind = kind
        self.models = []
        self.sections = []
        self.artifacts = {}
        self.selections = {}
        self.resource_links = {}
        self.metric_links = []
        self.inline_bytes = 0
        self.model_bytes = 0
        self.omitted = isinstance(title,str) and len(title)>256
        self.state = "ready"
        self.state_reason = ""

    def model(self, kind, intent, *, token, priority="context", disclosure="default", **data):
        model_id = _id("model", self.scope_id, kind, token)
        model = {"id": model_id, "type": kind, **data}
        encoded = len(_canonical(model))
        if (len(self.models) >= MAX_MODELS or self.model_bytes + encoded > MAX_MODEL_BYTES):
            self.omitted = True
            return None
        if any(item["id"] == model_id for item in self.models):
            raise ValueError("Duplicate adapter model ID")
        self.models.append(model)
        self.model_bytes += encoded
        self.sections.append({"id": _id("section", self.scope_id, model_id),
                              "intent": intent, "model_ref": model_id,
                              "priority": priority, "disclosure": disclosure})
        return model_id

    def item(self, label, *, token, kind="json", value=MISSING, provider_handle=None,
             description="", name="", source="", location=None, unavailable_reason=None):
        ref = _id("ref", self.scope_id, token)
        item = {"ref": ref, "label": _label(label), "kind": kind if
                isinstance(kind, str) and SAFE_ID.fullmatch(kind) else "json"}
        if description := _text(description):
            item["description"] = description
        if source := _text(source):
            item["source"] = source
        if location is not None:
            self.selections[ref] = dict(location)
        if (self.source == "provider" and _legacy_handle(provider_handle)):
            item.update(handle=ref, availability="unknown",
                        reason="Provider handle; availability checked when opened.")
            self.artifacts[ref] = {"kind": "provider", "handle": provider_handle,
                                   "name": _label(name, item["label"]), **(location or {})}
        elif value is not MISSING:
            copied, size = _copy_json(value, min(MAX_INLINE, MAX_INLINE_TOTAL - self.inline_bytes))
            if copied is not MISSING:
                item.update(handle=ref, availability="available")
                self.inline_bytes += size
                self.artifacts[ref] = {"kind": "inline", "value": copied,
                                       "name": _label(name, item["label"]),
                                       **(location or {})}
            else:
                item.update(availability="unavailable",
                            reason="Inline evidence exceeds the bounded projection or is malformed. Inspect the original legacy detail.")
                self.omitted = True
        else:
            item.update(availability="unavailable",
                        reason=unavailable_reason or "No supported retrieval handle was recorded. Inspect original legacy evidence.")
        return item

    def cap(self, items):
        if len(items) > MAX_ITEMS:
            self.omitted = True
        return items[:MAX_ITEMS]

    def diagnostic(self, label, value, items, evidence, *, token, location=None):
        if value is MISSING:
            return
        copied, _ = _copy_json(value, 64 * 1024)
        if copied is not MISSING and len(_canonical(copied)) <= 2048 and _display_safe(copied):
            items.append({"label": _label(label), "value": copied})
        else:
            entry = self.item(label, token=token, value=value, location=location,
                              description="Exact legacy evidence; read-only.")
            evidence.append(entry)
            items.append({"label": _label(label), "ref": entry["ref"]})

    def finish(self):
        if self.omitted and self.state == "ready":
            self.state = "partial"
            self.state_reason = "Some legacy evidence exceeds this bounded projection or could not be represented. The original legacy detail remains available."
        envelope = {"api": API, "resource": {"kind": self.kind, "id": self.resource_id,
                     "revision": self.revision}, "view": self.view, "title": self.title,
                    "state": self.state, "models": self.models, "sections": self.sections,
                    "actions": []}
        if self.state != "ready":
            envelope["state_reason"] = self.state_reason or "No verified presentation data is available."
        # A capped/omitted model cannot accidentally authorize a hidden handle.
        declared = {item["ref"] for model in self.models
                    if model["type"] in ("evidence_list", "artifact_list")
                    for item in model["items"]}
        linked = {item["ref"] for model in self.models if model["type"] == "resource_list" for item in model["items"]}
        return LegacyPresentation(envelope,
                                  {ref: data for ref, data in self.artifacts.items() if ref in declared},
                                  {ref: data for ref, data in self.selections.items() if ref in declared},
                                  {ref: data for ref, data in self.resource_links.items() if ref in linked})


def _metric(builder, key, value, *, token, hints=None, total=None, description="", unit=None, objective=None):
    hints = _mapping(hints)
    column = _mapping(_mapping(hints.get("columns")).get(key))
    name = _label(column.get("label"), _label(str(key), "Recorded metric"))
    # A legacy denominator is a count only if both numerator and denominator
    # really are counts. Preserve all other numeric values unscaled.
    fmt = {"kind": "decimal"}
    args = {}
    if _finite(value):
        if (type(value) is int and type(total) is int and 0 <= value <= total and 0 < total <= 2**53-1):
            fmt = {"kind": "count"}
            args["denominator"] = total
        elif hints.get("format") == "ratio" and 0 <= value <= 1:
            fmt = {"kind": "fraction"}
        elif type(value) is int:
            fmt = {"kind": "integer"}
    else:
        value = None
        args["missing_reason"] = "Legacy value is missing, nonnumeric, nonfinite, or outside exact numeric range. Inspect the original evidence."
    description = "\n".join(text for text in (_text(column.get("description")),
                   _text(description), _text(hints.get("guide"))) if text)
    raw_unit = unit or hints.get("unit")
    unit = _text(raw_unit) if isinstance(raw_unit,str) and len(raw_unit)<=80 else None
    unit = unit or None
    objective = objective if objective in ("minimize", "maximize") else "unknown"
    model_id = builder.model("metric_comparison", "compare_outcomes", token=token, priority="primary",
                  metric_id=_id("metric", builder.scope_id, token, str(key)), label=name,
                  unit=unit, format=fmt, objective={"kind": objective}, value=value,
                  comparison={"status": "unknown", "reason": "Legacy evidence does not establish an independently comparable baseline and protocol."},
                  **({"description": _text(description)} if description else {}), **args)
    if model_id:
        target = column.get("file") if isinstance(column.get("file"),str) else key
        if isinstance(target,str):
            builder.metric_links.append((model_id,target))


def _steps(detail):
    return [(li, si, loop, step) for li, loop in enumerate(_array(detail.get("loops")))
            if isinstance(loop, dict) for si, step in enumerate(_array(loop.get("steps")))
            if isinstance(step, dict)]


def _select(entries, loop, step, *, final_loop):
    if loop is None and step is None:
        last = [entry for entry in entries if entry[0] == final_loop]
        if not last:
            return None
        return next((entry for entry in last if entry[3].get("status") in ("running", "failed", "queued")), last[-1])
    if type(loop) is not int or loop < 0 or type(step) is not int or step < 0:
        return None
    return next((entry for entry in entries if entry[:2] == (loop, step)), None)


def _location(li, si):
    return {"loop": li, "step": si}


def _timeline(builder, entries, *, configured_execution=False):
    events, refs = [], []
    # Never synthesize unrecorded graph phases. Queue details include actual
    # configured pending stages, and only those are marked not observed.
    for li, si, loop, step in builder.cap(entries):
        stage = _label(step.get("title") or step.get("stage"), "Saved stage")
        raw_status = step.get("status")
        status = _status(raw_status, archival=builder.source in ("archive", "journal", "history"))
        observed = not (configured_execution and status == "pending")
        location = _location(li, si)
        item = builder.item(stage, token=("timeline", li, si), value=location,
                            location=location, description="Saved stage selection.")
        refs.append(item)
        event = {"id": _id("event", builder.scope_id, li, si), "label": stage,
                 "status": status, "observed": observed, "loop": li + 1,
                 "ref": item["ref"]}
        if date := _date_text(step.get("date")):
            event["time"] = date
        if reason := _text(step.get("summary")):
            event["detail"] = reason
        events.append(event)
    if events:
        # Keep references in the same envelope and resolvable by the host.
        if builder.model("evidence_list", "inspect_evidence", token="timeline-refs",
                         priority="advanced", disclosure="on_demand", items=refs):
            builder.model("timeline", "track_workflow", token="timeline",
                          priority="primary" if builder.view == "workflow" else "advanced",
                          disclosure="default" if builder.view == "workflow" else "on_demand",
                          events=events,
                          description="Recorded stages and explicitly configured pending execution stages; absence is not a skipped or failed stage.")


def _selected_metrics(builder, step, li, si):
    output = _mapping(step.get("output"))
    state = _mapping(step.get("state"))
    hints = _mapping(step.get("presentation"))
    metrics = _mapping(step.get("metrics"))
    if not metrics:
        metrics = _mapping(output.get("metrics"))
    for index, (key, value) in enumerate(list(metrics.items())[:60]):
        _metric(builder, key, value, token=("metric", li, si, index),
                hints=hints, total=step.get("total"))
    if len(metrics) > 60:
        builder.omitted = True
    # Explicit result metrics in a saved output are evidence, not other
    # arbitrary numeric state fields or metrics from a previous stage.
    results = _array(output.get("experiment_results"))
    for ri, result in enumerate(results[:20]):
        result = _mapping(result)
        result_metrics = _mapping(result.get("metrics"))
        if len(result_metrics)>20:
            builder.omitted=True
        invalid_evidence = bool(result.get("missing_evidence") or result.get("error") or result.get("synthetic")) or result.get("passed") is False or any(result.get(k) in ("failed","partial","incomplete","unverified","cancelled","canceled","blocked","error","timed_out") for k in ("evidence_status","status"))
        for mi, (key, value) in enumerate(list(result_metrics.items())[:20]):
            _metric(builder, key, None if invalid_evidence else value, token=("result-metric", li, si, ri, mi),
                    description="Stored result: " + _label(result.get("proposal_name") or result.get("experiment_id"), "Unnamed experiment") +
                    ("; failed or incomplete evidence. The raw recorded value remains inspectable." if invalid_evidence else ""))
    if len(results) > 20:
        builder.omitted = True
    stage = step.get("stage")
    if isinstance(stage, str):
        extension = _mapping(_mapping(output.get("extensions")).get(stage))
        if not extension:
            extension = _mapping(_mapping(state.get("extensions")).get(stage))
        evidence = _mapping(_mapping(_mapping(state.get("extension_metadata")).get(stage)).get("evidence"))
        if len(evidence)>30:
            builder.omitted=True
        for key, info in list(evidence.items())[:30]:
            info = _mapping(info)
            if info.get("kind") == "metric" and key in extension:
                _metric(builder, key, extension[key], token=("extension-metric", li, si, key),
                        description=_text(info.get("description")), unit=info.get("unit"),
                        objective=info.get("objective"))


def _recorded_metric_table(builder, entries, li):
    """Retain same-loop observations previously shown as an Explorer trend.

    Legacy hints name a series, ratio/display unit, and optional trend flag;
    they do not establish a common evaluation protocol or optimization
    direction. Even if labels/denominators agree, display values only, never
    infer a line, relative change or comparable baseline.
    """
    observations = []
    for _, si, _, step in (entry for entry in entries if entry[0] == li):
        metrics = _mapping(step.get("metrics"))
        if not metrics:
            continue
        observations.append((si, step, metrics))
    if len(observations) < 2:
        return
    observations = builder.cap(observations)
    definitions = {}
    rows = []
    refs = []
    for si, step, metrics in observations:
        hints = _mapping(step.get("presentation"))
        columns = _mapping(hints.get("columns"))
        total = step.get("total")
        raw_unit = hints.get("unit")
        unit = _text(raw_unit) if isinstance(raw_unit,str) and len(raw_unit)<=80 else None
        unit = unit or None
        if len(metrics)>100:
            builder.omitted=True
            metrics = dict(list(metrics.items())[:100])
        # Explicit aliases are legitimate; two keys in a single step bearing
        # the same alias must remain separate, not silently overwrite a value.
        names = {}
        for key in metrics:
            alias = _mapping(columns.get(key)).get("series")
            names[key] = alias if isinstance(alias,str) and alias.strip() and len(alias)<=160 else str(key)
        counts = {}
        for name in names.values():
            counts[name] = counts.get(name, 0) + 1
        values = {}
        for key, value in metrics.items():
            name = names[key]
            grouping = (name, str(key) if counts[name]>1 else "")
            column = _mapping(columns.get(key))
            numeric = value if _finite(value) else None
            denominator = None
            fmt = "decimal"
            if type(total) is int and 0 < total <= 2**53-1 and (numeric is None or type(numeric) is int and 0 <= numeric <= total):
                denominator = total
                fmt = "count"
            elif hints.get("format")=="ratio" and (numeric is None or 0<=numeric<=1):
                fmt = "fraction"
            signature = (grouping, fmt, denominator, unit)
            if signature not in definitions:
                label = _label(column.get("label") or name)
                # Distinct representations remain distinct columns. Do not
                # combine counts of different sample sizes into one series.
                if denominator is not None:
                    label = _label(label + f" (total {denominator})")
                elif fmt == "fraction":
                    label = _label(label + " (ratio)")
                definitions[signature] = {
                    "id": _id("column", builder.scope_id, li, signature),
                    "label": label, "unit": unit, "format": {"kind":fmt},
                    "objective": {"kind":"unknown"},
                    **({"denominator":denominator} if denominator is not None else {}),
                }
            values[signature] = numeric
        title = _label(step.get("title") or step.get("stage"), "Saved stage")
        trend = hints.get("trend")
        excluded = trend is False or (trend is None and step.get("stage") in ("reference", "collect-smoke"))
        row_label = _label(f"Step {si+1} · {title}" + (" · excluded from legacy trend" if excluded else ""))
        ref = _id("ref", builder.scope_id, "metric-table-stage", li, si)
        # Selection-only reference. No artificial file handle or payload.
        refs.append({"ref":ref,"label":_label("Open " + row_label),"kind":"stage_selection",
                     "availability":"available","description":"Navigate to this exact saved stage."})
        builder.selections[ref] = _location(li, si)
        rows.append((si,row_label,_status(step.get("status")),ref,values))
    if not definitions:
        return
    if not builder.model("evidence_list","inspect_evidence",token=("metric-table-refs",li),
                         priority="advanced",disclosure="on_demand",items=refs):
        return
    signatures = list(definitions)
    # Avoid oversized tables; every column uses the exact representation
    # declared in that stage and every missing cell is explicit. Remaining
    # overflow is flagged by the existing bounded projection policy.
    for start in range(0,len(signatures),12):
        batch = signatures[start:start+12]
        table_rows = []
        for si,label,status,ref,values in rows:
            if not any(sig in values for sig in batch):
                continue
            cells = []
            for sig in batch:
                value = values.get(sig)
                cell = {"column_id":definitions[sig]["id"],"value":value}
                if value is None:
                    cell["missing_reason"] = ("The recorded metric is missing or nonnumeric." if sig in values
                                              else "This metric representation was not recorded at this stage.")
                cells.append(cell)
            table_rows.append({"id":_id("row",builder.scope_id,li,si),"label":label,
                               "status":status,"values":cells,"evidence_refs":[ref]})
        if table_rows:
            if not builder.model("comparison_table","compare_trials",token=("recorded-metrics",li,start),
                             priority="context",disclosure="default" if start==0 else "on_demand",
                             columns=[definitions[sig] for sig in batch],rows=table_rows,
                             comparison={"status":"unknown","reason":"Legacy evidence does not establish a shared evaluation protocol or optimization direction."},
                             description="Recorded values across saved steps in this loop. Distinct formats and denominators are separate columns. Use the exact stage links to inspect the evidence; this is not a scientific trend or ranked comparison."):
                break


def _step_evidence(builder, step, li, si, previous=None):
    location = _location(li, si)
    state = _mapping(step.get("state"))
    groups = _mapping(step.get("groups"))
    output = _mapping(step.get("output"))
    evidence, files, diagnostics = [], [], []
    for origin, values in (("Recorded group", groups), ("Written output", output)):
        for index, (name, value) in enumerate(list(values.items())[:100]):
            evidence.append(builder.item(_humanize(name), token=(origin, li, si, index),
                                         value=value, description=origin, location=location))
        if len(values) > 100:
            builder.omitted = True
    if "events" in state:
        evidence.append(builder.item("Execution events", token=("events", li, si),
                                     value=state["events"], location=location))
    # Legacy settings disclosure and the fallback recorded-fields panel
    # previously shown inline must remain accessible as exact saved evidence.
    settings = _text(_mapping(step.get("presentation")).get("settings"))
    if settings and state:
        evidence.append(builder.item(settings, token=("settings",li,si),value=state,
                                     description="Saved settings and recorded fields.",location=location))
    elif state and not evidence and not step.get("total") and not _array(step.get("files")):
        evidence.append(builder.item("Recorded fields",token=("recorded-fields",li,si),
                                     value=state,description="Saved stage fields.",location=location))
    original_names = {}
    for index, file in enumerate(builder.cap(_array(step.get("files")))):
        if not isinstance(file, dict):
            builder.omitted = True
            continue
        name = _label(file.get("name") or file.get("file"), "Unnamed artifact")
        files.append(builder.item(name, token=("file", li, si, index, name, file.get("handle")),
                                  kind=file.get("kind") or "file",
                                  value=file["value"] if "value" in file else MISSING,
                                  provider_handle=file.get("handle"),
                                  name=name, source=_text(step.get("source")),
                                  description=_text(file.get("description")), location=location))
        original_names[files[-1]["ref"]] = file.get("name") or file.get("file")
    # State/changes remain available as exact raw evidence. Do not compute a
    # speculative change across unlike or absent snapshots. Previous source
    # and current state remain independently inspectable.
    if builder.view == "diagnostics":
        for name, value in (("Selected state", step.get("state", MISSING)),
                            ("Selected groups", step.get("groups", MISSING)),
                            ("Written output", step.get("output", MISSING)),
                            ("Legacy presentation hints", step.get("presentation", MISSING)),
                            ("Original step metadata", {key: val for key, val in step.items()
                                if key not in ("state", "groups", "output", "presentation")})):
            builder.diagnostic(name, value, diagnostics, evidence,
                               token=("diagnostic", li, si, name), location=location)
        if previous is not None:
            builder.diagnostic("Previous recorded snapshot", previous[3].get("state", previous[3].get("groups", {})),
                               diagnostics, evidence, token=("previous", previous[0], previous[1]),
                               location=_location(previous[0], previous[1]))
    evidence=builder.cap(evidence)
    if evidence:
        builder.model("evidence_list", "inspect_evidence", token=("step-evidence", li, si),
                      priority="primary" if builder.view=="evidence" else "context",
                      disclosure="default" if builder.view=="evidence" else "on_demand", items=evidence)
    if files:
        model_id=builder.model("artifact_list", "inspect_artifacts", token=("step-files", li, si),
                      priority="primary" if builder.view=="evidence" else "context",
                      disclosure="default" if builder.view=="evidence" else "on_demand", items=files)
        if model_id:
            for metric_id,name in builder.metric_links:
                refs=[file["ref"] for file in files if original_names[file["ref"]]==name]
                if len(refs)==1:
                    metric=next(model for model in builder.models if model["id"]==metric_id)
                    metric["evidence_refs"]=refs
    if diagnostics:
        # Some evidence may be capped, so no dangling diagnostic refs.
        declared={item["ref"] for model in builder.models if model["type"]=="evidence_list" for item in model["items"]}
        diagnostics=[item if "ref" not in item or item["ref"] in declared else
                     {"label":item["label"],"value":"Original legacy evidence is outside the bounded projection."}
                     for item in diagnostics]
        builder.model("diagnostics", "inspect_diagnostics", token=("stage-diagnostic", li, si),
                      priority="diagnostic", disclosure="default", items=builder.cap(diagnostics))


def _run(builder, detail, entries, selected, *, default_selection=False):
    if selected is None:
        builder.state = "empty" if default_selection and not entries else "unavailable"
        builder.state_reason = "No saved stages were recorded." if default_selection and not entries else "The selected saved loop or stage is unavailable."
        if detail.get("job") is not None:
            job = _mapping(detail["job"])
            builder.model("status","monitor_health",token="job-empty",priority="primary",
                          status=_status(job.get("state")),label="Execution status",
                          reason="No saved stage evidence is available.")
        return
    li, si, _, step = selected
    raw_status = step.get("status")
    status = _status(raw_status, archival=builder.source in ("archive", "history", "journal"))
    job = _mapping(detail.get("job"))
    if job and builder.view == "overview" and default_selection:
        status = _status(job.get("state"))
        if job.get("dependency_status") == "blocked":
            status = "blocked"
    reason = _text(job.get("blocked_reason") if status=="blocked" else step.get("summary"))
    summary = _text(step.get("summary"))
    state = _mapping(step.get("state"))
    output = _mapping(step.get("output"))
    status_data = {"status": status, "label": _label(step.get("title") or step.get("stage"), "Saved stage")}
    if reason:
        status_data["reason"] = reason
    if date := _date_text(step.get("date")):
        status_data["updated_at"] = date
    if status in ("unknown","unavailable","stale","error"):
        status_data["reason"] = reason or "Legacy status was not recorded or is not recognized."
    builder.model("status", "monitor_health", token=("status", li, si), priority="primary", **status_data)
    if builder.view == "overview":
        if direction := _text(state.get("research_direction") or state.get("root_research_direction")):
            builder.model("objective","understand_objective", token=("direction", li, si),
                          priority="primary", text=direction)
        if summary:
            builder.model("finding","understand_finding",token=("summary", li, si),
                          priority="primary", text=summary,
                          status="unknown" if status in ("failed","blocked","pending","queued","running","unknown","unavailable") else "observed",
                          limitations=["Recorded legacy summary; not independent verification of a scientific claim."])
        _selected_metrics(builder, step, li, si)
        _recorded_metric_table(builder, entries, li)
        decision = _mapping(output.get("decision") or output.get("director_decision") or
                            (state.get("director_decision") if step.get("stage")=="director" else None))
        if text := _text(decision.get("direction") or decision.get("action")):
            builder.model("decision","understand_decision",token=("decision", li, si),text=text,
                          status="recorded",
                          **({"rationale":_text(decision.get("reason"))} if _text(decision.get("reason")) else {}))
    if builder.view in ("overview","workflow"):
        _timeline(builder, entries, configured_execution=bool(job) or builder.source=="execution")
        if job and builder.view=="workflow":
            stages=_array(job.get("stages"))
            result_keys=_mapping(job.get("results"))
            if stages and all(isinstance(name,str) for name in stages):
                mapped = {"succeeded":"completed","completed":"completed","failed":"failed","blocked":"blocked","cancelled":"cancelled","running":"running","queued":"queued"}.get(status,"unknown")
                completed=sum(name in result_keys for name in stages)
                if mapped=="completed" and completed!=len(stages):
                    mapped="partial"
                builder.model("progress","monitor_progress", token="queue-progress", status=mapped,
                              completed=completed, total=len(stages),
                              reason="Configured execution stages with recorded results; not scientific success.")
    previous = entries[entries.index(selected)-1] if entries.index(selected)>0 else None
    _step_evidence(builder, step, li, si, previous)


def _record_graph(builder, graph, token):
    graph = _mapping(graph)
    nodes, edges, keys = [], [], {}
    for node in builder.cap(_array(graph.get("nodes"))):
        node = _mapping(node)
        key=(node.get("entity_type"),node.get("key"))
        if not all(isinstance(x,str) and x for x in key) or key in keys:
            continue
        identifier=_id("node",builder.scope_id,token,*key)
        keys[key]=identifier
        nodes.append({"id":identifier,"label":_label(node.get("label") or node.get("name") or key[1]),
                      **({"kind":key[0]} if SAFE_ID.fullmatch(key[0]) else {})})
    for index, edge in enumerate(_array(graph.get("edges"))[:400]):
        edge=_mapping(edge)
        lhs=(edge.get("source_type"),edge.get("source_key"))
        rhs=(edge.get("target_type"),edge.get("target_key"))
        if not all(isinstance(x,str) for x in (*lhs,*rhs)) or lhs not in keys or rhs not in keys:
            continue
        edges.append({"id":_id("edge",builder.scope_id,token,index,*lhs,*rhs),
                      "source":keys[lhs],"target":keys[rhs],
                      "label":_label(edge.get("relation_type"),"Recorded relation")})
    if nodes:
        builder.model("graph","explore_relationships",token=token,priority="advanced",
                      disclosure="on_demand",nodes=nodes,edges=edges)


def _record(builder, detail, loop=None, step=None):
    run=_mapping(detail.get("run"))
    record=_mapping(run.get("record"))
    summary=_mapping(run.get("summary"))
    backend=_mapping(detail.get("backend"))
    if not run:
        builder.state="empty"
        builder.state_reason="No saved record was returned."
        return
    builder.model("status","monitor_health",token="record-status",priority="primary",
                  status="recorded",label="Saved record",
                  **({"updated_at":_date_text(summary.get("created_at"))}
                     if _date_text(summary.get("created_at")) else {}))
    evidence, artifacts, diagnostics=[],[],[]
    panels=[panel for panel in _array(run.get("text_panels")) if isinstance(panel,dict) and panel.get("body")]
    record_artifacts=_array(_mapping(backend.get("mongo")).get("artifacts"))
    selected_panel=None
    selected_assets=False
    if loop is not None or step is not None:
        count=len(panels)+bool(record_artifacts) or 1
        if loop!=0 or type(step) is not int or not 0<=step<count:
            builder.state="unavailable"
            builder.state_reason="The selected saved record section is unavailable."
        elif step<len(panels):
            selected_panel=step
        elif record_artifacts:
            selected_assets=True
        else:
            builder.diagnostic("Run summary",summary,diagnostics,evidence,token="summary-selected",location=_location(0,0))
    if selected_panel is not None:
        panel = panels[selected_panel]
        if body := _text(panel.get("body")):
            builder.model("diagnostics", "inspect_diagnostics", token=("selected-panel",selected_panel),
                          priority="primary", disclosure="default",
                          items=[{"label":_label(panel.get("title"),"Saved record section"),"value":body}])
    if builder.view=="overview":
        metadata=_mapping(record.get("metadata"))
        if direction:=_text(summary.get("root_research_direction") or metadata.get("research_direction")):
            builder.model("objective","understand_objective",token="record-direction",priority="primary",text=direction)
        if assessment:=_text(summary.get("assessment") or record.get("summary")):
            builder.model("finding","understand_finding",token="record-assessment",priority="primary",
                          text=assessment,status="observed",limitations=["Recorded assessment, not independently verified."])
        hypothesis=_text(_mapping(metadata.get("proposal")).get("hypothesis") or metadata.get("hypothesis"))
        support=summary.get("hypothesis_supported")
        if hypothesis:
            builder.model("hypothesis","evaluate_hypothesis",token="record-hypothesis",text=hypothesis,
                          status="observed" if support is True else "inconclusive" if support is False else "unknown",
                          limitations=["Recorded legacy hypothesis support: "+str(support).lower()+
                                       ("; false support does not establish contradiction." if support is False else "; not independently verified.")])
        elif type(support) is bool:
            builder.model("finding","understand_finding",token="record-hypothesis-flag",
                          text="Recorded hypothesis supported: "+str(support).lower(),status="observed",
                          limitations=["The hypothesis text was not recorded in this view."])
        if "primary_metric_value" in summary:
            _metric(builder,summary.get("primary_metric_name") or "Primary metric",
                    summary.get("primary_metric_value"),token="record-primary-metric")
        for i,item in enumerate(_array(run.get("next_steps"))[:20]):
            item=_mapping(item)
            if text:=_text(item.get("suggested_direction") or item.get("title")):
                builder.model("decision","understand_decision",token=("next-step",i),
                              text=text,status="proposed",
                              **({"rationale":_text(item.get("rationale"))} if _text(item.get("rationale")) else {}))
    indexed=list(enumerate(panels))
    if selected_panel is not None:
        indexed=[indexed[selected_panel]]+[pair for pair in indexed if pair[0]!=selected_panel]
    for i,panel in builder.cap(indexed):
        evidence.append(builder.item(panel.get("title"),token=("text-panel",i),kind="text",
                                     location=_location(0,i),value=panel["body"],
                                     description="Stored record text panel; section order, not execution chronology."))
    for i,artifact in enumerate(builder.cap(record_artifacts)):
        if not isinstance(artifact,dict):
            continue
        name=_label(artifact.get("file_name") or artifact.get("artifact_name") or artifact.get("artifact_type"),"Saved artifact")
        artifacts.append(builder.item(name,token=("record-blob",i),kind="file",location=_location(0,len(panels)),
                                      unavailable_reason="Saved artifact metadata exists; no safe blob preview handle is declared by this legacy record."))
        entry=builder.item(name+" metadata",token=("record-artifact-metadata",i),value=artifact,
                                     location=_location(0,len(panels)),description="Original metadata, not a verified blob download.")
        if selected_assets:
            evidence.insert(i,entry)
        else:
            evidence.append(entry)
    family=_mapping(run.get("family"))
    if builder.view in ("workflow","evidence","overview"):
        _record_graph(builder,_mapping(backend.get("neo4j")),"record-graph")
        _record_graph(builder,family.get("graph"),"family-graph")
        members, related = [],[]
        profile = detail.get("profile_name")
        for i,item in enumerate(builder.cap(_array(family.get("runs")))):
            item=_mapping(item)
            if item.get("record_id"):
                record_id = item.get("record_id")
                explicit_profile = item.get("profile_name") or item.get("profile") or profile
                if isinstance(record_id,str) and isinstance(profile,str) and profile and explicit_profile == profile:
                    ref = _id("ref",builder.scope_id,"family-link",i,record_id)
                    related.append({"ref":ref, "label":_label(item.get("title") or item.get("proposal_name"),"Saved family member"),"kind":"record","status":"recorded"})
                    builder.resource_links[ref]={"profile":profile,"record_id":record_id}
                members.append(builder.item(item.get("title") or item.get("proposal_name"),
                                            token=("family-member",i),value=item,
                                            description="Recorded related family member."))
        evidence.extend(members)
        if related:
            builder.model("resource_list","browse_resources",token="record-family-links",items=related,priority="context",disclosure="default")
    if builder.view=="diagnostics":
        for name,value in (("Saved record",run.get("record",MISSING)),("Record summary",run.get("summary",MISSING)),
                           ("Related family",run.get("family",MISSING)),("Handoff draft and saved records",run.get("handoff",MISSING)),
                           ("Proposal seed draft and saved records",run.get("proposal_seed",MISSING)),
                           ("Next steps",run.get("next_steps",MISSING)),("Original backend diagnostics",detail.get("backend",MISSING))):
            builder.diagnostic(name,value,diagnostics,evidence,token=("record-diagnostic",name))
    if evidence:
        builder.model("evidence_list","inspect_evidence",token="record-evidence",
                      priority="primary" if builder.view=="evidence" or selected_panel is not None or selected_assets else "context",
                      disclosure="default" if builder.view=="evidence" or selected_panel is not None or selected_assets else "on_demand",items=builder.cap(evidence))
    if artifacts:
        builder.model("artifact_list","inspect_artifacts",token="record-artifacts",
                      priority="primary" if selected_assets else "context",
                      disclosure="default" if builder.view=="evidence" or selected_assets else "on_demand",
                      items=builder.cap(artifacts))
    if diagnostics:
        declared={item["ref"] for model in builder.models if model["type"]=="evidence_list" for item in model["items"]}
        diagnostics=[item if "ref" not in item or item["ref"] in declared else
                     {"label":item["label"],"value":"Original legacy evidence is outside the bounded projection."}
                     for item in diagnostics]
        builder.model("diagnostics","inspect_diagnostics",token="record-diagnostics",
                      priority="diagnostic",disclosure="default",items=builder.cap(diagnostics))


def adapt_legacy_detail(detail: dict, *, resource_id: str, source: str,
                        scope_id: str | None = None, view: str = "overview",
                        loop: int | None = None, step: int | None = None) -> LegacyPresentation:
    """Map an already-loaded scoped legacy detail; never resolve an ID or path.

    `resource_id` is the host's valid resource identity, `scope_id` distinguishes
    identical local keys in different providers. Explicit loop/step select
    exact zero-based legacy indices; absent indices follow the legacy current/last-stage selection.
    Re-running with identical inputs yields identical revision and opaque
    handles. Artifacts are lookup-only; unknown files never become paths.
    """
    if not isinstance(source,str) or not isinstance(view,str) or source not in SOURCES or view not in VIEWS:
        raise ValueError("Unsupported legacy presentation source or view")
    if not isinstance(resource_id,str) or not SAFE_ID.fullmatch(resource_id):
        raise ValueError("Expected a host-validated semantic resource ID")
    detail=_mapping(detail)
    run=_mapping(detail.get("run"))
    summary=_mapping(run.get("summary"))
    record=_mapping(run.get("record"))
    title=detail.get("title") or summary.get("proposal_name") or record.get("title")
    kind={"record":"record","execution":"execution","journal":"campaign","archive":"archive"}.get(source,"run")
    if source=="provider" and isinstance(detail.get("kind"),str) and detail["kind"] in KINDS:
        kind=detail["kind"]
    try:
        builder=_Builder(resource_id,scope_id or resource_id,source,view,detail,title,kind)
    except (ValueError,TypeError,RecursionError,UnicodeError):
        builder=_Builder(resource_id,scope_id or resource_id,source,view,{},title,kind)
        builder.state="unavailable"
        builder.state_reason="Malformed legacy detail cannot be safely fingerprinted. Inspect the original legacy detail."
        return builder.finish()
    if source=="record":
        _record(builder,detail,loop,step)
    else:
        entries=_steps(detail)
        selected=_select(entries,loop,step,final_loop=len(_array(detail.get("loops")))-1)
        default_selection=loop is None and step is None
        if default_selection and (source=="execution" or _mapping(detail.get("job"))):
            current=_mapping(detail.get("job")).get("stage")
            selected=next((entry for entry in reversed(entries) if entry[3].get("stage")==current),selected)
        _run(builder,detail,entries,selected,default_selection=default_selection)
    return builder.finish()
