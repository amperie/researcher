"""Additive, read-only presentation integration.

The legacy key resolver conflates primary provider ids with some local ids.
Here a resource is an explicit source/namespace/key/profile tuple. Neither
presentation declarations nor the browser can choose arbitrary provider methods,
paths, URLs, or artifact handles.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import OrderedDict
from threading import Lock
from dataclasses import dataclass
from subprocess import TimeoutExpired
from typing import Any, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from core.graph.history import safe
from researcher.contracts import negotiate_presentation
from web import progress, service
from navigator.archive import identity

router = APIRouter(prefix="/api/presentation/v1", tags=["presentation"])
Source = Literal["provider", "history", "journal", "execution", "archive", "record"]
View = Literal["overview", "workflow", "evidence", "diagnostics"]
ListSource = Literal["workspace", "archive", "record"]

# Prevent the new projection/preview route from returning an unbounded raw body.
# This leaves legacy endpoints and their payloads unchanged.
MAX_DETAIL_BYTES = 16 * 1024 * 1024
MAX_ARTIFACT_BYTES = 8 * 1024 * 1024
_PROVIDER_ID = re.compile(r"[\w.-]+")
_NAMESPACE = re.compile(r"provider(?:0|[1-9][0-9]*)")
_SEMANTIC_ID = re.compile(r"[A-Za-z0-9_.:~-]{1,160}")
_HANDLE = re.compile(r"[A-Za-z0-9_.-]{1,256}")
_READ_SUGGESTIONS = frozenset(
    ("open_artifact", "download_artifact", "open_resource", "copy_link", "refresh")
)


def _digest(value: Any) -> str:
    """Stable content token, not a provider assertion or an authentication key."""
    encoded = _encode(value)
    return hashlib.sha256(encoded).hexdigest()


def _encode(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()


def _bounded(value: Any, maximum: int, message: str) -> Any:
    try:
        if len(_encode(value)) > maximum:
            raise HTTPException(413, message)
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise HTTPException(422, "Evidence is not valid JSON") from None
    return value


class _ProjectionCache:
    """Bounded immutable projection cache; a fresh source digest is required.

    In particular, cached descriptors never authorize a stale artifact. The
    endpoint re-resolves source content before any cache lookup.
    """

    def __init__(self, max_entries=64, max_bytes=16 * 1024 * 1024):
        self._entries = OrderedDict()
        self._max_entries = max_entries
        self._max_bytes = max_bytes
        self._bytes = 0
        self._lock = Lock()

    def get(self, key):
        with self._lock:
            body = self._entries.get(key)
            if body is not None:
                self._entries.move_to_end(key)
        return json.loads(body) if body is not None else None

    def put(self, key, value):
        try:
            body = _encode(value)
        except (ValueError, TypeError, OverflowError, RecursionError):
            return
        if len(body) > self._max_bytes:
            return
        with self._lock:
            old = self._entries.pop(key, None)
            if old is not None:
                self._bytes -= len(old)
            self._entries[key] = body
            self._bytes += len(body)
            while self._bytes > self._max_bytes or len(self._entries) > self._max_entries:
                _, old = self._entries.popitem(last=False)
                self._bytes -= len(old)


_cache = _ProjectionCache()


def _segment(value: str) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= 512
        and value not in (".", "..")
        and not any(c in value for c in ("/", "\\"))
        and not any(ord(c) < 32 or ord(c) == 127 for c in value)
    )


@dataclass(frozen=True)
class ResourceScope:
    source: Source
    key: str
    namespace: str = ""
    profile: str = ""

    def __post_init__(self):
        if self.source not in ("provider", "history", "journal", "execution", "archive", "record"):
            raise HTTPException(422, "Unknown resource source")
        if not _segment(self.key):
            raise HTTPException(422, "Invalid resource key")
        if self.source == "provider":
            if not _PROVIDER_ID.fullmatch(self.key) or self.profile:
                raise HTTPException(422, "Invalid provider resource key or profile")
            if self.namespace and not _NAMESPACE.fullmatch(self.namespace):
                raise HTTPException(422, "Invalid provider namespace")
        elif self.namespace:
            raise HTTPException(422, "Namespaces apply only to provider resources")
        if self.source == "record":
            if not _segment(self.profile):
                raise HTTPException(422, "A record requires its profile")
        elif self.profile:
            raise HTTPException(422, "Profiles apply only to record resources")
        required_prefix = {"history": "history-", "journal": "journal-", "execution": "job-"}.get(self.source)
        if required_prefix and not self.key.startswith(required_prefix):
            raise HTTPException(422, "Resource key does not match its source")

    @property
    def id(self) -> str:
        return "scope-" + _digest([self.source, self.namespace, self.key, self.profile])

    @property
    def semantic_id(self) -> str:
        if _SEMANTIC_ID.fullmatch(self.key) and self.key not in (".", ".."):
            return self.key
        return self.id

    @property
    def legacy_id(self) -> str:
        if self.source == "provider" and self.namespace:
            return self.namespace + "~" + self.key
        if self.source == "record":
            return f"record-{self.profile}-{self.key}"
        return self.key

    def public(self) -> dict[str, Any]:
        return {
            "source": self.source, "namespace": self.namespace,
            "key": self.key, "profile": self.profile,
            "id": self.id, "legacy_id": self.legacy_id,
        }


def _scope(
    source: Source,
    key: str = Query(min_length=1, max_length=512),
    namespace: str = Query(default="", max_length=32),
    profile: str = Query(default="", max_length=512),
) -> ResourceScope:
    return ResourceScope(source, key, namespace, profile)


def _provider(scope: ResourceScope):
    # extensions() instantiates manifests without starting executables.
    for namespace, plugin in progress.extensions():
        if namespace == scope.namespace:
            if plugin is not None:
                return plugin
            break
    raise HTTPException(404, "Evidence provider unavailable")


def _read_detail(request: Request, scope: ResourceScope, plugin=None) -> dict:
    if scope.source == "provider":
        if plugin is None:
            plugin = _provider(scope)
        if "explorer.detail" not in plugin.methods:
            raise HTTPException(404, "Original evidence is unavailable from this provider")
        data = progress.extension_call(plugin, scope.legacy_id, scope.key, "explorer.detail")
    elif scope.source == "record":
        if not getattr(request.app.state, "presentation_records_enabled", False):
            raise HTTPException(404, "Saved records unavailable")
        try:
            data = service.get_run_bundle(scope.profile, scope.key)
        except KeyError:
            raise HTTPException(404, "Saved record unavailable") from None
    elif scope.source == "archive":
        reader = getattr(request.app.state, "presentation_archive_detail", None)
        if reader is None:
            raise HTTPException(404, "Archive unavailable")
        data = reader(scope.key)
    else:
        readers = {
            "execution": progress.execution_detail,
            "history": progress.history_detail,
            "journal": progress.journal_detail,
        }
        data = readers[scope.source](scope.key)
    if not isinstance(data, dict):
        raise HTTPException(404, "Original evidence unavailable")
    if scope.source != "record" and not isinstance(data.get("loops"), list):
        raise HTTPException(404, "Original evidence has no valid workflow")
    return _bounded(safe(data), MAX_DETAIL_BYTES, "Original evidence exceeds the presentation limit")


def _record_sections(detail: dict) -> dict:
    """Match saved-record section order from the existing browser.

    The synthetic list is navigation only, never recorded execution history.
    """
    run = detail.get("run") or {}
    backend = detail.get("backend") or {}
    if not isinstance(run, dict) or not isinstance(backend, dict):
        return {"loops": []}
    panels = run.get("text_panels") or []
    steps = [
        {"title": p.get("title") or "Saved section", "stage": p.get("title") or "Saved section",
         "status": "recorded", "date": ""}
        for p in panels if isinstance(p, dict) and p.get("body")
    ] if isinstance(panels, list) else []
    mongo = backend.get("mongo") or {}
    if isinstance(mongo, dict) and mongo.get("artifacts"):
        steps.append({"title": "Stored artifacts", "stage": "artifacts", "status": "recorded", "date": ""})
    if not steps:
        steps.append({"title": "Run summary", "stage": "summary", "status": "recorded", "date": ""})
    return {"loops": [{"title": "Saved record · section order", "steps": steps}]}


def _selection(detail: dict | None, loop: int | None, step: int | None, *, record: bool = False, execution: bool = False) -> dict:
    """Describe only captured stages. Explicit impossible indices never retarget."""
    if detail is not None and record:
        detail = _record_sections(detail)
    raw = detail.get("loops", []) if detail else []
    loops = []
    for part in raw:
        title = part.get("title") if isinstance(part, dict) else None
        stages = part.get("steps") if isinstance(part, dict) else None
        steps = []
        if isinstance(stages, list):
            for item in stages:
                row = item if isinstance(item, dict) else {}
                steps.append({
                    name: row[name] if isinstance(row.get(name), str) else ""
                    for name in ("title", "status", "stage", "date")
                })
        loops.append({"title": title if isinstance(title, str) else "", "steps": steps})
    explicit = loop is not None or step is not None
    if not loops:
        if explicit:
            raise HTTPException(404, "Selected workflow stage is unavailable")
        return {"loop": None, "step": None, "loops": [], "explicit": False}
    job = detail.get("job") if detail else None
    active_stage = job.get("stage") if execution and isinstance(job, dict) else None
    active_location = next(
        ((li, si) for li in reversed(range(len(loops))) for si in reversed(range(len(loops[li]["steps"])))
         if active_stage and loops[li]["steps"][si]["stage"] == active_stage), None
    ) if not explicit else None
    l = active_location[0] if active_location else len(loops) - 1 if loop is None else loop
    if l >= len(loops):
        raise HTTPException(404, "Selected loop is unavailable")
    steps = loops[l]["steps"]
    if step is not None:
        if step >= len(steps):
            raise HTTPException(404, "Selected step is unavailable")
        s = step
    elif active_location:
        s = active_location[1]
    elif not steps:
        s = None
    elif record:
        s = 0
    else:
        # Same latest policy as the existing workspace (first active/problem
        # step, otherwise latest observed step).
        s = next((i for i, item in enumerate(steps) if item["status"] in ("running", "failed", "queued")), len(steps) - 1)
    return {"loop": l, "step": s, "loops": loops, "explicit": explicit, "kind": "record_sections" if record else "workflow"}


def _legacy_link(scope: ResourceScope, view: View, selection: dict) -> str:
    params = {"run": scope.legacy_id}
    if selection.get("loop") is not None:
        params.update(loop=selection["loop"])
    if selection.get("step") is not None:
        params.update(step=selection["step"])
    params["view"] = {"overview": "evidence", "workflow": "evidence", "evidence": "files", "diagnostics": "state"}[view]
    return "/#" + urlencode(params)


def _issue(message: str, path: str = "/") -> dict:
    return {"path": path, "message": message}


def _provider_actions(document: dict) -> None:
    """Native declarations can recommend reads, never authorize host writes."""
    for action in document.get("actions", []):
        if action["kind"] not in _READ_SUGGESTIONS and action["availability"] == "available":
            action["availability"] = "disabled"
            action["disabled_reason"] = "This provider declaration cannot authorize the application action."


def _visible_refs(document: dict) -> set[str]:
    """References only from documented semantic fields; inert JSON stays inert."""
    models = {model["id"]: model for model in document.get("models", [])}
    refs = set()

    def add_evidence(owner):
        refs.update(owner.get("evidence_refs", []))

    for section in document.get("sections", []):
        model = models.get(section["model_ref"])
        if model is None:
            continue
        add_evidence(model)
        typ = model["type"]
        if typ in ("artifact_list", "evidence_list", "resource_list"):
            refs.update(item["ref"] for item in model["items"])
        elif typ == "comparison_table":
            for row in model["rows"]:
                add_evidence(row)
                for cell in row["values"]:
                    add_evidence(cell)
        elif typ == "series":
            for series in model["series"]:
                for point in series["points"]:
                    add_evidence(point)
        elif typ == "graph":
            for part in ("nodes", "edges"):
                for item in model[part]:
                    add_evidence(item)
        elif typ in ("timeline", "diagnostics"):
            for item in model["events" if typ == "timeline" else "items"]:
                if "ref" in item:
                    refs.add(item["ref"])
    for action in document.get("actions", []):
        if action.get("kind") in ("open_artifact", "download_artifact", "open_resource", "open_record") and action.get("availability") == "available":
            if action.get("target_ref") is not None:
                refs.add(action["target_ref"])
    return refs


def _native_artifacts(document: dict) -> dict[str, dict]:
    """Authorize declared handles referenced by an accepted model/section/action."""
    refs = _visible_refs(document)
    artifacts = {}
    for model in document.get("models", []):
        if model.get("type") not in ("artifact_list", "evidence_list"):
            continue
        for item in model["items"]:
            handle = item.get("handle")
            ref = item["ref"]
            if ref in refs and isinstance(handle, str) and _HANDLE.fullmatch(handle) and handle not in (".", ".."):
                if item.get("availability") not in ("unavailable", "expired", "pending"):
                    artifacts[ref] = {"kind": "provider", "handle": handle}
    return artifacts


def _disable_artifacts(document: dict, refs: set[str], reason: str) -> None:
    if not refs:
        return
    for model in document.get("models", []):
        if model["type"] not in ("artifact_list", "evidence_list"):
            continue
        for item in model["items"]:
            if item["ref"] in refs:
                item.pop("handle", None)
                item["availability"] = "unavailable"
                item["reason"] = reason
    for action in document.get("actions", []):
        if action["kind"] in ("open_artifact", "download_artifact") and action.get("target_ref") in refs:
            action["availability"] = "disabled"
            action["disabled_reason"] = reason


def _native_links(plugin, scope: ResourceScope, document: dict) -> list[dict]:
    """Only bind a local resource ref to existing same-provider list membership.

    A semantic resource ref isn't intrinsically a URL or a lookup path.
    A listing must establish the exact local key (or an observed trial child).
    """
    refs = _visible_refs(document)
    targets = {
        item["ref"] for model in document.get("models", [])
        if model["type"] == "resource_list" for item in model["items"]
        if item["ref"] in refs and _PROVIDER_ID.fullmatch(item["ref"])
    }
    links = []
    if not targets:
        return links
    if scope.key in targets:
        links.append({"ref": scope.key, "kind": "resource", "scope": scope.public()})
        targets.remove(scope.key)
    if not targets or "explorer.runs" not in plugin.methods:
        return links
    try:
        payload = plugin.call("explorer.runs", live=False)
        rows = payload["runs"]
        if not isinstance(rows, list) or len(rows) > 10_000 or payload.get("next_cursor"):
            return links
        # Ambiguity cannot be resolved from a truncated provider listing.
        # Fail closed instead of inspecting only a prefix of candidates.
        if sum(len(row.get("trials", [])) for row in rows if isinstance(row, dict) and isinstance(row.get("trials"), list)) > 20_000:
            return links
        candidates = {}
        def remember(ref, link):
            if ref in targets:
                candidates.setdefault(ref, []).append(link)
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str):
                continue
            try:
                parent = ResourceScope("provider", row["id"], namespace=scope.namespace)
            except HTTPException:
                continue
            remember(row["id"], {"ref": row["id"], "kind": "resource", "scope": parent.public()})
            raw_trials = row.get("trials")
            for trial in raw_trials if isinstance(raw_trials, list) else []:
                if not isinstance(trial, dict):
                    continue
                ref = trial.get("id")
                li, si = trial.get("loop"), trial.get("step")
                if (isinstance(ref, str) and type(li) is int and type(si) is int
                        and min(li, si) >= 0 and max(li, si) <= 9_007_199_254_740_991):
                    remember(ref, {"ref": ref, "kind": "stage", "scope": parent.public(), "loop": li, "step": si})
        links.extend(v[0] for v in candidates.values() if len(v) == 1)
    except (TimeoutExpired, RuntimeError, OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        pass  # Keep the declaration readable, but don't fabricate a link.
    return links


def _legacy_links(scope: ResourceScope, document: dict, selection: dict, cached: dict) -> list[dict]:
    refs = _visible_refs(document)
    links = []
    for ref, location in cached.get("selections", {}).items():
        if ref not in refs or not isinstance(location, dict):
            continue
        li, si = location.get("loop"), location.get("step")
        if type(li) is not int or type(si) is not int or min(li, si) < 0:
            continue
        if li >= len(selection["loops"]) or si >= len(selection["loops"][li]["steps"]):
            continue
        links.append({"ref": ref, "kind": "stage", "scope": scope.public(), "loop": li, "step": si})
    if scope.source == "record":
        for ref, location in cached.get("resource_links", {}).items():
            if ref not in refs or location.get("profile") != scope.profile:
                continue
            try:
                target = ResourceScope("record", location["record_id"], profile=scope.profile)
            except (HTTPException, KeyError, TypeError, AttributeError):
                continue
            links.append({"ref": ref, "kind": "resource", "scope": target.public()})
    return links



def _native(plugin, scope: ResourceScope, view: View) -> dict:
    from researcher.semantic import compile_semantic

    result = plugin.call("explorer.presentation", key=scope.key, view=view)
    # Validate the provider's actual declaration before sanitizing: NaN, unknown
    # fields and a forged resource identity must not be 'fixed' by redaction.
    cache_key = None
    try:
        cache_key = ("native", scope.id, view, _digest(result))
    except (ValueError, TypeError, OverflowError, RecursionError):
        pass
    if cache_key is not None and (cached := _cache.get(cache_key)) is not None:
        return cached
    compiled = compile_semantic(result, resource_id=scope.key, view=view)
    if compiled.get("presentation") is not None:
        # Match existing evidence redaction. Validate again in case a redacted
        # identifier/field changes the structure. Only the validated copy exits.
        redacted = safe(compiled["presentation"])
        final = compile_semantic(redacted, resource_id=scope.key, view=view)
        compiled = {
            **final,
            "issues": compiled.get("issues", []) + final.get("issues", []),
            "unavailable_sections": compiled.get("unavailable_sections", []) + final.get("unavailable_sections", []),
        }
        if compiled.get("presentation") is not None:
            _provider_actions(compiled["presentation"])
    if cache_key is not None:
        _cache.put(cache_key, compiled)
    return compiled


def _record_link_candidates(detail: dict | None, scope: ResourceScope) -> list[dict]:
    """Preserve legacy explicit saved-record links without authorizing a write.

    The client also verifies the exact profile+ID against the independent
    record listing. We never infer a link from a title or experiment ID.
    """
    if scope.source == "record" or not isinstance(detail, dict):
        return []
    profile, ids = detail.get("profile"), detail.get("record_ids")
    if not isinstance(profile, str) or not isinstance(ids, list):
        return []
    candidates, seen = [], set()
    for key in ids[:500]:
        if not isinstance(key, str) or key in seen:
            continue
        try:
            target = ResourceScope("record", key, profile=profile)
        except HTTPException:
            continue
        candidates.append(target.public())
        seen.add(key)
    return candidates


def _build(request: Request, scope: ResourceScope, view: View, loop: int | None, step: int | None, *, resolve_links: bool = True) -> tuple[dict, dict, Any]:
    """Resolve afresh; never let a stale client declaration authorize an artifact."""
    plugin = _provider(scope) if scope.source == "provider" else None
    origin_error = None
    try:
        detail = _read_detail(request, scope, plugin)
    except HTTPException as exc:
        detail, origin_error = None, exc
    except (RuntimeError, ValueError, OSError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
        detail, origin_error = None, HTTPException(404, "Original evidence unavailable")
    selection = _selection(
        detail, loop, step, record=scope.source == "record",
        execution=scope.source == "execution" or bool(detail and isinstance(detail.get("job"), dict)),
    )

    native_attempt = False
    issues: list[dict] = []
    unavailable: list[dict] = []
    presentation = None
    artifacts: dict[str, dict] = {}
    links: list[dict] = []
    if plugin and not selection["explicit"] and negotiate_presentation(plugin.manifest):
        native_attempt = True
        try:
            compiled = _native(plugin, scope, view)
            issues.extend(compiled.get("issues", []))
            unavailable.extend(compiled.get("unavailable_sections", []))
            presentation = compiled.get("presentation")
            if presentation is not None:
                artifacts = _native_artifacts(presentation)
                if resolve_links:
                    links = _native_links(plugin, scope, presentation)
        except TimeoutExpired:
            issues.append(_issue("Presentation provider timed out; original evidence remains available if captured."))
        except (RuntimeError, ValueError, OSError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
            issues.append(_issue("Presentation provider unavailable or returned invalid data."))
    fallback = presentation is None
    if fallback:
        if detail is None:
            if origin_error is not None:
                raise origin_error
            raise HTTPException(404, "Presentation unavailable")
        from web.semantic_adapter import adapt_legacy_detail
        from researcher.semantic import compile_semantic

        selected_loop = selection["loop"] if selection["explicit"] else None
        selected_step = selection["step"] if selection["explicit"] else None
        cache_key = ("legacy", scope.id, view, selected_loop, selected_step, _digest(detail))
        cached = _cache.get(cache_key)
        if cached is None:
            mapped = adapt_legacy_detail(
                detail, resource_id=scope.semantic_id, scope_id=scope.id,
                source=scope.source, view=view, loop=selected_loop, step=selected_step,
            )
            validated = compile_semantic(mapped.envelope, resource_id=scope.semantic_id, view=view)
            cached = {"validated": validated, "artifacts": mapped.artifacts,
                      "selections": mapped.selections, "resource_links": getattr(mapped, "resource_links", {})}
            _cache.put(cache_key, cached)
        validated = cached["validated"]
        presentation = validated.get("presentation")
        issues.extend(validated.get("issues", []))
        unavailable.extend(validated.get("unavailable_sections", []))
        if presentation is None:
            raise HTTPException(422, "Unable to normalize original evidence")
        # A localized compiler error can remove a model; use only declared
        # artifact refs that survive normalization. Inline artifacts also use
        # generated opaque handles in the declarative model.
        declarations = _native_artifacts(presentation)
        artifacts = {ref: descriptor for ref, descriptor in cached["artifacts"].items() if ref in declarations}
        if resolve_links:
            links = _legacy_links(scope, presentation, selection, cached)
    if plugin is not None and "explorer.artifact" not in plugin.methods:
        disabled_refs = {ref for ref, value in artifacts.items() if value.get("kind") == "provider"}
        _disable_artifacts(presentation, disabled_refs, "The provider has no registered artifact reader.")
        artifacts = {ref: value for ref, value in artifacts.items() if ref not in disabled_refs}
    if detail is None:
        issues.append(_issue("Original evidence unavailable. This presentation is not the original record."))
    if fallback and native_attempt and not issues:
        issues.append(_issue("Native presentation unavailable; original evidence shown instead."))
    # Host content token binds scope, requested view, stage and exact approved
    # descriptor set (including inline contents), even if a provider accidentally
    # reuses a revision. It is stateless across server restarts/workers.
    binding = None
    if plugin is not None:
        # Namespace numbering is compatible with old links, but reconfiguring a
        # manifest at that namespace must invalidate earlier artifact snapshots.
        try:
            manifest_path = plugin.manifest.path
            info = manifest_path.stat()
            binding = _digest([str(manifest_path), info.st_mtime_ns, info.st_size])
        except (AttributeError, OSError, TypeError):
            binding = scope.id
    revision = _digest([scope.id, binding, view, loop, step, presentation, artifacts])
    response = {
        "scope": scope.public(),
        "presentation": presentation,
        "revision": revision,
        "issues": safe(issues),
        "unavailable_sections": safe(unavailable),
        "fallback": fallback,
        "native_attempted": native_attempt,
        "selection": selection,
        "legacy_link": _legacy_link(scope, view, selection),
        "links": links,
        "record_links": _record_link_candidates(detail, scope),
        "original_evidence_available": detail is not None,
    }
    return _bounded(response, MAX_DETAIL_BYTES, "Presentation exceeds the response limit"), artifacts, plugin


@router.get("/resource")
def resource(
    request: Request,
    scope: ResourceScope = Depends(_scope),
    view: View = "overview",
    loop: int | None = Query(default=None, ge=0, le=1_000_000),
    step: int | None = Query(default=None, ge=0, le=1_000_000),
):
    response, _, _ = _build(request, scope, view, loop, step)
    return response


@router.get("/original")
def original(request: Request, scope: ResourceScope = Depends(_scope)):
    try:
        return {"scope": scope.public(), "detail": _read_detail(request, scope)}
    except HTTPException:
        raise
    except (RuntimeError, ValueError, OSError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
        raise HTTPException(404, "Original evidence unavailable") from None


@router.get("/artifact")
def artifact(
    request: Request,
    scope: ResourceScope = Depends(_scope),
    view: View = "overview",
    loop: int | None = Query(default=None, ge=0, le=1_000_000),
    step: int | None = Query(default=None, ge=0, le=1_000_000),
    revision: str = Query(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$"),
    ref: str = Query(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9_.:~-]+$"),
):
    response, artifacts, plugin = _build(request, scope, view, loop, step, resolve_links=False)
    if revision != response["revision"]:
        raise HTTPException(409, "Presentation changed; refresh before opening evidence")
    descriptor = artifacts.get(ref)
    if not descriptor:
        raise HTTPException(404, "Artifact reference is unavailable in this presentation")
    if descriptor.get("kind") == "inline" and "value" in descriptor:
        return _bounded(descriptor["value"], MAX_ARTIFACT_BYTES, "Artifact exceeds the preview limit")
    if descriptor.get("kind") == "provider" and scope.source == "provider" and plugin:
        handle = descriptor.get("handle")
        if _segment(handle) and "explorer.artifact" in plugin.methods:
            data = progress.extension_call(plugin, scope.legacy_id, scope.key, "explorer.artifact", handle=handle)
            return _bounded(data, MAX_ARTIFACT_BYTES, "Artifact exceeds the preview limit")
    raise HTTPException(404, "Artifact cannot be resolved by this resource")


def _workspace_scope(item: dict) -> ResourceScope:
    key = item["id"]
    if "namespace" in item:
        namespace = item["namespace"]
        if not isinstance(namespace, str) or (namespace and (not namespace.endswith("~") or not key.startswith(namespace))):
            raise HTTPException(422, "Invalid provider listing identity")
        return ResourceScope("provider", key[len(namespace):], namespace.removesuffix("~"))
    for prefix, source in (("job-", "execution"), ("history-", "history"), ("journal-", "journal")):
        if key.startswith(prefix):
            return ResourceScope(source, key)
    raise HTTPException(422, "Unknown workspace listing source")


def _listed(item: dict, scope: ResourceScope) -> dict:
    value = {
        **scope.public(),
        "title": item.get("title") or item.get("proposal_name") or "",
        "status": item.get("status") or "recorded",
        "kind": item.get("kind") or ("Archive" if scope.source == "archive" else "Record"),
        "last": item.get("last") or item.get("created_at") or "",
        "legacy": item,
    }
    trials = []
    raw_trials = item.get("trials")
    seen_trials = set()
    for trial in raw_trials if isinstance(raw_trials, list) else []:
        if not isinstance(trial, dict):
            continue
        if (not _segment(trial.get("id")) or type(trial.get("loop")) is not int
                or type(trial.get("step")) is not int or min(trial["loop"], trial["step"]) < 0
                or max(trial["loop"], trial["step"]) > 9_007_199_254_740_991):
            continue
        child_id = (trial["id"], trial["loop"], trial["step"])
        if child_id in seen_trials:
            continue
        seen_trials.add(child_id)
        trials.append({
            **scope.public(),
            "id": "trial-" + _digest([scope.id, trial["id"], trial["loop"], trial["step"]]),
            "legacy_id": trial["id"],
            "title": trial.get("title") or "",
            "status": trial.get("status") or "recorded",
            "kind": trial.get("kind") or "Trial",
            "last": trial.get("last") or "",
            "parent": scope.id,
            "loop": trial["loop"], "step": trial["step"],
            "legacy": trial,
        })
    value["trials"] = trials
    if scope.source == "provider" and isinstance(item.get("parent"), str):
        try:
            parent = _workspace_scope({"id": item["parent"], "namespace": item["namespace"]})
            value["parent"] = parent.id
        except (HTTPException, KeyError, TypeError, AttributeError):
            pass
    return value


@router.get("/resources")
def resources(
    request: Request, source: ListSource = "workspace",
    live: bool = False, refresh: bool = False,
    profile: str | None = Query(default=None, max_length=512),
    limit: int | None = Query(default=None, ge=1, le=500),
    cursor: str | None = Query(default=None, max_length=4096),
):
    """Typed lists independently fetched per origin, so failures remain local."""
    if source == "workspace":
        if profile is not None:
            raise HTTPException(422, "Profile filters apply to saved records only")
        payload = progress.runs(live=live, limit=limit, cursor=cursor)
    elif source == "archive":
        if live or limit is not None or cursor is not None or profile is not None:
            raise HTTPException(422, "Unsupported archive listing parameters")
        reader = getattr(request.app.state, "presentation_archive_runs", None)
        if reader is None:
            raise HTTPException(404, "Archive unavailable")
        payload = reader(refresh=refresh)
    else:
        if live or cursor is not None:
            raise HTTPException(422, "Unsupported saved record listing parameters")
        if not getattr(request.app.state, "presentation_records_enabled", False):
            raise HTTPException(404, "Saved records unavailable")
        from pymongo.errors import PyMongoError
        from web import historical
        count = 500 if limit is None else limit
        rows = service.list_run_summaries(profile_name=profile, limit=count)
        known = {(row["profile_name"], row["record_id"]) for row in rows}
        alerts = []
        try:
            rows.extend(row for row in historical.rows(profile, count)
                        if (row["profile_name"], row["stored_id"]) not in known)
        except PyMongoError:
            alerts.append("Historical database discovery was incomplete. Check the database connection and read permissions.")
        rows.sort(key=lambda row: row.get("created_at") or "", reverse=True)
        rows = rows[:count]
        for row in rows:
            if row.get("root_run_family_id") and row.get("profile_name"):
                row["family_key"] = identity(row["profile_name"], row["root_run_family_id"])
        payload = {"runs": rows, "alerts": alerts}
    rows, alerts = [], list(payload.get("alerts", []))
    seen = set()
    for item in payload.get("runs", []):
        try:
            if source == "workspace":
                scope = _workspace_scope(item)
            elif source == "archive":
                scope = ResourceScope("archive", item["id"])
            else:
                scope = ResourceScope("record", item["record_id"], profile=item["profile_name"])
            if scope.id in seen:
                alerts.append("Duplicate listing identity ignored in one source.")
                continue
            rows.append(_listed(item, scope))
            seen.add(scope.id)
        except (HTTPException, KeyError, TypeError, AttributeError, ValueError, OverflowError):
            alerts.append("A listing item had an invalid resource identity.")
    return _bounded(
        safe({**payload, "runs": rows, "alerts": alerts}),
        MAX_DETAIL_BYTES,
        "Resource listing exceeds the presentation limit",
    )
