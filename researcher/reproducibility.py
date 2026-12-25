"""Dependency-free, versioned reproducibility evidence.

Evidence is not an assertion that an experiment is reproducible. Local hashes
are measured; remote declarations and missing information remain explicit.
"""
from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib import metadata
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit
import json
import math
import os
import platform
import re
import subprocess
import sys

from .storage import FileStore

VERSION = 1
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_REFERENCES = 32
_REQUIRED = (
    "configuration", "repository", "providers", "implementation", "dataset", "model",
    "protocol", "seeds", "environment", "worker", "artifacts",
)
_SECRET_KEYS = {
    "password", "passwd", "secret", "token", "api_key", "apikey", "private_key",
    "access_key", "auth_token", "authorization", "credential", "credentials",
    "cookie", "client_secret", "connection_string", "secret_key", "access_token",
}
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_SAFE_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+:/-]{0,191}\Z")


class ReproducibilityMismatch(ValueError):
    """An opt-in strict resume detected changed or unavailable prior inputs."""


def known(value: Any) -> dict:
    return {"status": "known", "value": value}


def declared(value: Any) -> dict:
    return {"status": "declared", "value": value, "reason": "provider/config declaration; not independently verified"}


def unknown(reason: str) -> dict:
    return {"status": "unknown", "reason": reason}


def _key_secret(key: str) -> bool:
    normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key)
    normalized = re.sub(r"[^a-z0-9]+", "_", normalized.lower()).strip("_")
    return normalized in _SECRET_KEYS or any(normalized.endswith("_" + part) for part in _SECRET_KEYS)


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): "[redacted]" if _key_secret(str(key)) else _redact(item)
                for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact(item) for item in value]
    if isinstance(value, str):
        # A URL may hide credentials in userinfo or query parameters.
        if "://" in value:
            try:
                parsed = urlsplit(value)
                if parsed.netloc:
                    host = parsed.hostname or ""
                    if parsed.port:
                        host += ":" + str(parsed.port)
                    return urlunsplit((parsed.scheme, host, parsed.path, "", ""))
            except ValueError:
                return "[unparsed URL]"
        return value
    if value is None or type(value) in (bool, int):
        return value
    if type(value) is float:
        return value if math.isfinite(value) else "[non-finite]"
    return {"type": type(value).__qualname__}


def configuration_digest(value: Any) -> str:
    """Hash normalized configuration with secret values removed; never expose raw config."""
    return sha256(json.dumps(_redact(value), sort_keys=True, ensure_ascii=True,
                             separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def file_evidence(path: Any, *, root: Path | None = None) -> dict:
    """Hash an explicitly referenced local regular file, bounded by size."""
    if not isinstance(path, (str, os.PathLike)) or not str(path):
        return unknown("no local file reference")
    raw = str(path)
    try:
        if "://" in raw:
            if not raw.startswith("file://"):
                return unknown("remote file is not locally accessible")
            parsed = urlsplit(raw)
            if parsed.netloc not in ("", "localhost"):
                return unknown("nonlocal file URI")
            from urllib.parse import unquote
            raw = unquote(parsed.path)
        target = Path(raw)
        if not target.is_absolute() and root is not None:
            target = root / target
        if not target.is_file():
            return unknown("local file unavailable")
        before = target.stat()
        if before.st_size > MAX_FILE_BYTES:
            return unknown("local file exceeds bounded hash size")
        digest = sha256()
        read = 0
        with FileStore.stream(target, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (before.st_dev, before.st_ino) != (opened.st_dev, opened.st_ino):
                return unknown("local file replaced before hashing")
            while chunk := stream.read(1024 * 1024):
                read += len(chunk)
                if read > MAX_FILE_BYTES:
                    return unknown("local file grew beyond bounded hash size")
                digest.update(chunk)
            finished = os.fstat(stream.fileno())
        after = target.stat()
        # Windows path stat and handle stat can report different ctime meanings.
        # Compare ctime within each source and all other fields across both.
        if (before.st_ctime_ns != after.st_ctime_ns or opened.st_ctime_ns != finished.st_ctime_ns
            or read != after.st_size or any(getattr(before, key) != getattr(info, key)
            for info in (opened, finished, after)
            for key in ("st_size", "st_mtime_ns", "st_dev", "st_ino"))):
            return unknown("local file changed during hashing")
        return known({"sha256": digest.hexdigest(), "bytes": read})
    except (OSError, ValueError, RuntimeError):
        return unknown("local file could not be read")


def repository_evidence(root: Path) -> dict:
    """Report commit and dirty state; a dirty tree is not an exact source revision."""
    def git(*args):
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                              text=True, timeout=2, check=True).stdout
    try:
        commit = git("rev-parse", "HEAD").strip()
        if not re.fullmatch(r"[0-9a-f]{40,64}", commit):
            return unknown("repository revision unavailable")
        dirty = bool(git("status", "--porcelain", "--untracked-files=normal").strip())
        return known({"commit": commit, "dirty": dirty})
    except (OSError, ValueError, subprocess.SubprocessError):
        return unknown("Git repository metadata unavailable")


@lru_cache(maxsize=1)
def _dependency_versions() -> dict:
    try:
        packages = {}
        for dist in metadata.distributions():
            name = dist.metadata.get("Name")
            if name:
                packages[name.lower()] = dist.version
        return known(dict(sorted(packages.items())))
    except Exception:
        return unknown("installed distribution metadata unavailable")


def _label(value: Any) -> str | None:
    if isinstance(value, str) and _SAFE_LABEL.fullmatch(value) and "://" not in value:
        return value
    return None


def environment_evidence(root: Path) -> dict:
    lock = unknown("no supported lockfile present")
    for name in ("uv.lock", "poetry.lock", "requirements.lock", "Pipfile.lock"):
        candidate = root / name
        if candidate.is_file():
            lock = file_evidence(candidate)
            if lock["status"] == "known":
                lock = known({"kind": name, **lock["value"]})
            break
    container = os.environ.get("RESEARCHER_CONTAINER_DIGEST")
    container_evidence = (declared(container) if container and re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", container)
                          else unknown("container digest not declared"))
    constraints = file_evidence(Path(__file__).resolve().parent.parent / "constraints" / "py312-linux.txt")
    if constraints["status"] == "known":
        constraints = known({"kind": "tested controller constraints (not a lockfile)", **constraints["value"]})
    return known({"python": platform.python_version(), "implementation": platform.python_implementation(),
                  "dependency_versions": deepcopy(_dependency_versions()), "lockfile": lock,
                  "tested_constraints": constraints, "container": container_evidence})


def provider_evidence(spec: dict, root: Path) -> dict:
    """Measure only local provider entrypoints, never imply remote worker code."""
    command = spec.get("command") or []
    files = []
    if isinstance(command, list):
        for i, token in enumerate(command[:MAX_REFERENCES]):
            if not isinstance(token, str):
                continue
            candidate = None
            if i and command[i - 1] == "-m" and re.fullmatch(r"[A-Za-z_][\w.]*", token):
                path = root.joinpath(*token.split("."))
                candidate = path.with_suffix(".py")
                if not candidate.is_file():
                    candidate = path / "__main__.py"
            elif Path(token).suffix in {".py", ".sh", ".js", ".rb", ".pl", ".ps1", ".exe"}:
                candidate = root / token
            if candidate is not None:
                files.append(file_evidence(candidate))
    version = _label(spec.get("version") or spec.get("provider_version"))
    return known({
        "manifest_sha256": configuration_digest(spec),
        "api": _label(spec.get("api")) or "unknown",
        "provider_version": declared(version) if version else unknown("provider version not declared"),
        "local_entrypoints": known(files) if files else unknown("no accessible declared local source entrypoint"),
        "remote_worker_source": unknown("controller cannot infer actual remote worker source"),
    })


def _safe_revision(item: dict) -> dict:
    result = {}
    for key in ("sha256", "checksum", "revision", "version", "dataset_revision", "model_revision"):
        value = item.get(key)
        valid = _label(value)
        if valid:
            result[key] = valid
    return result


def _records(value: Any, *, kind: str, root: Path) -> dict:
    if isinstance(value, str):
        value = [{"path": value}]
    elif isinstance(value, dict):
        value = [value]
    if not isinstance(value, list) or not value:
        return unknown(f"no {kind} references supplied")
    entries = []
    for item in value[:MAX_REFERENCES]:
        if not isinstance(item, dict):
            entries.append(unknown(f"{kind} reference has no locally verifiable metadata"))
            continue
        local = next((item.get(k) for k in ("script_path", "file_path", "path", "local_path",
                                            "dataset_path", "model_path", "uri")
                      if isinstance(item.get(k), str) and item.get(k)), None)
        code = item.get("code") if kind == "implementation" else None
        revision = _safe_revision(item)
        observed = file_evidence(local, root=root)
        inline = None
        if isinstance(code, str) and code:
            try:
                inline = known({"sha256": sha256(code.encode()).hexdigest()})
            except UnicodeEncodeError:
                inline = unknown("inline source is not valid UTF-8")
        if observed["status"] == "unknown" and not revision and inline is None:
            entries.append(observed)
        else:
            entry = {"local": observed, "declared": declared(revision) if revision else unknown("revision not declared")}
            if inline is not None:
                entry["inline_source"] = inline
                if observed["status"] == "known" and inline["status"] == "known":
                    entry["source_matches_file"] = inline["value"]["sha256"] == observed["value"]["sha256"]
            entries.append(entry)
    if len(value) > MAX_REFERENCES:
        entries.append(unknown("reference count exceeds bounded capture limit"))
    return known(entries)


def state_evidence(state: dict, *, root: Path) -> dict:
    """Extract explicitly named inputs; no recursive filesystem discovery."""
    seed_values = {}
    for source in (state, state.get("trial_parameters") or {}, state.get("execution_config") or {}):
        if isinstance(source, dict):
            for key in ("seed", "random_seed", "random_state"):
                if type(source.get(key)) in (int, str):
                    seed_values[key] = source[key] if type(source[key]) is int else configuration_digest(source[key])
    return {
        "implementation": _records(state.get("implementations") or state.get("implementation") or state.get("script_path"),
                                   kind="implementation", root=root),
        "dataset": _records(state.get("datasets") or state.get("experiment_artifacts") or
                            state.get("dataset") or state.get("dataset_path"), kind="dataset", root=root),
        "model": _records(state.get("models") or state.get("model") or state.get("model_path"), kind="model", root=root),
        "seeds": declared(seed_values) if seed_values else unknown("no random seed supplied"),
        "artifacts": _records(state.get("artifact_records"), kind="artifact", root=root),
    }


def planned_config_evidence(steps: list, *, root: Path) -> list:
    """Hash all explicitly referenced step-config inputs without conflating step seeds."""
    evidence = []
    for i, step in enumerate(steps[:MAX_REFERENCES]):
        config = step.get("config")
        if not isinstance(config, dict):
            continue
        observed = state_evidence(config, root=root)
        visible = {k: v for k, v in observed.items()
                   if k in {"implementation", "dataset", "model"} and v["status"] != "unknown"}
        # Retain explicit missing path declarations as unknown evidence.
        for key, aliases in {
            "implementation": ("implementation", "implementations", "script_path"),
            "dataset": ("dataset", "datasets", "dataset_path", "experiment_artifacts"),
            "model": ("model", "models", "model_path"),
        }.items():
            if any(k in config for k in aliases):
                visible[key] = observed[key]
        if visible:
            evidence.append({"step": i + 1, "references": visible})
    if len(steps) > MAX_REFERENCES:
        evidence.append(unknown("step count exceeds bounded planned file capture"))
    return evidence


def capture_manifest(*, scope: str, config: Any, root: Path | str, providers: dict[str, dict],
                     state: dict | None = None, protocol: Any = None, remote: bool = False) -> dict:
    """Create an input manifest; controller and remote evidence remain distinct."""
    root = Path(root)
    state = state or {}
    profile_seed = {k: config[k] for k in ("seed", "random_seed", "random_state")
                    if isinstance(config, dict) and type(config.get(k)) in (int, str)}
    inputs = state_evidence({**profile_seed, **state}, root=root)
    inputs.update({
        "configuration": known({"sha256": configuration_digest(config), "secrets_redacted": True}),
        "repository": repository_evidence(root),
        "providers": known(deepcopy(providers)) if providers else unknown("provider metadata unavailable"),
        "protocol": known({"sha256": configuration_digest(protocol)}) if protocol is not None else unknown("evaluation protocol not supplied"),
        "environment": environment_evidence(root),
        "worker": known({"scope": "controller", "system": platform.system(), "machine": platform.machine(),
                         "cpu_count": os.cpu_count(), "actual_worker": unknown("remote worker identity/hardware not reported" if remote else "provider worker hardware not measured separately")}),
    })
    manifest = {"schema_version": VERSION, "scope": scope, "inputs": inputs,
                "resume": {"classification": "new", "changed_fields": [], "unavailable_fields": []}}
    return complete_manifest(manifest)


def _contains_unknown(value: Any) -> bool:
    if isinstance(value, dict):
        return value.get("status") in {"unknown", "declared"} or value.get("source_matches_file") is False or any(_contains_unknown(v) for v in value.values())
    if isinstance(value, list):
        return any(_contains_unknown(v) for v in value)
    return False


def complete_manifest(manifest: dict) -> dict:
    missing = [key for key in _REQUIRED if _contains_unknown(
        manifest.get("output_artifacts") if key == "artifacts" and "output_artifacts" in manifest
        else manifest["inputs"].get(key, unknown("missing")))]
    repo = manifest["inputs"].get("repository", {}).get("value") or {}
    if repo.get("dirty") and "repository" not in missing:
        missing.append("repository")
    manifest["evidence_complete"] = not missing
    manifest["incomplete_fields"] = sorted(missing)
    return manifest


def validate_manifest(manifest: Any) -> None:
    """Validate framework-owned, versioned envelope without JSON Schema dependencies."""
    if (not isinstance(manifest, dict) or type(manifest.get("schema_version")) is not int
            or manifest["schema_version"] != VERSION or manifest.get("scope") not in {"campaign_step", "graph_run", "trial"}
            or not isinstance(manifest.get("inputs"), dict)
            or set(manifest["inputs"]) != set(_REQUIRED)
            or not isinstance(manifest.get("resume"), dict)
            or type(manifest.get("evidence_complete")) is not bool
            or not isinstance(manifest.get("incomplete_fields"), list)):
        raise ValueError("Invalid or unsupported reproducibility manifest")
    for key, evidence in manifest["inputs"].items():
        if not isinstance(evidence, dict) or evidence.get("status") not in {"known", "declared", "unknown"}:
            raise ValueError(f"Invalid reproducibility evidence: {key}")
        if evidence["status"] == "unknown" and not isinstance(evidence.get("reason"), str):
            raise ValueError(f"Unknown reproducibility evidence needs reason: {key}")
        if evidence["status"] != "unknown" and "value" not in evidence:
            raise ValueError(f"Missing reproducibility evidence value: {key}")
    if "resume_inputs" in manifest:
        observed = manifest["resume_inputs"]
        if (not isinstance(observed, dict) or set(observed) - {"implementation", "dataset", "model", "seeds", "artifacts"}
                or any(not isinstance(v, dict) or v.get("status") not in {"known", "declared", "unknown"}
                       for v in observed.values())):
            raise ValueError("Invalid post-effect reproducibility evidence")
    if "resume_configuration" in manifest and not isinstance(manifest["resume_configuration"], dict):
        raise ValueError("Invalid post-effect configuration evidence")
    if "identity" in manifest and not isinstance(manifest["identity"], dict):
        raise ValueError("Invalid reproducibility identity")
    resume = manifest["resume"]
    if (resume.get("classification") not in {"new", "exact", "incomplete", "legacy_incomplete", "intentional_variation"}
            or any(not isinstance(resume.get(key), list) or not all(isinstance(x, str) for x in resume[key])
                   for key in ("changed_fields", "unavailable_fields"))):
        raise ValueError("Invalid reproducibility resume comparison")


def resume_manifest(current: dict, previous: dict | None, *, policy: str = "annotate",
                    fields: tuple[str, ...] = ("configuration", "repository", "providers", "environment",
                                                "protocol", "implementation", "dataset", "model", "seeds"),
                    legacy: bool = False) -> dict:
    """Compare known inputs; never label missing evidence as an exact reproduction."""
    if policy not in ("annotate", "strict"):
        raise ValueError("reproducibility_policy must be annotate or strict")
    validate_manifest(current)
    out = deepcopy(current)
    changed, unavailable = [], []
    if previous is None:
        out["resume"]["classification"] = "legacy_incomplete" if legacy else "new"
        return out
    validate_manifest(previous)
    for key in fields:
        old = (previous.get("resume_inputs") or {}).get(key, previous["inputs"][key])
        if key == "configuration" and "resume_configuration" in previous:
            old = previous["resume_configuration"]
        new = current["inputs"][key]
        if old == new:
            if _contains_unknown(old):
                unavailable.append(key)
            continue
        if old.get("status") == "unknown" or new.get("status") == "unknown":
            unavailable.append(key)
            if old.get("status") != "unknown" and new.get("status") == "unknown" and policy == "strict":
                changed.append(key + ":unavailable")
        else:
            changed.append(key)
    if changed and policy == "strict":
        raise ReproducibilityMismatch("Reproducibility inputs changed: " + ", ".join(sorted(changed)) +
                                      "; use a new run for intentional variation")
    out["resume"] = {"classification": ("intentional_variation" if changed else "incomplete" if unavailable or
                                          not out["evidence_complete"] or not previous["evidence_complete"] else "exact"),
                     "changed_fields": sorted(changed), "unavailable_fields": sorted(unavailable)}
    return out


def refresh_manifest(manifest: dict, state: dict, *, root: Path | str) -> dict:
    """Capture post-effect state separately; never rewrite pre-effect evidence."""
    out = deepcopy(manifest)
    out["resume_inputs"] = state_evidence(state, root=Path(root))
    out["output_artifacts"] = deepcopy(out["resume_inputs"]["artifacts"])
    if out["resume_inputs"]["seeds"]["status"] == "unknown" and out["inputs"]["seeds"]["status"] != "unknown":
        out["resume_inputs"]["seeds"] = deepcopy(out["inputs"]["seeds"])
    # Missing inputs remain explicitly missing; a disappearing local file is
    # not described by its old hash. The pre-effect snapshot remains intact.
    out["input_changes_during_effect"] = sorted(
        key for key, value in out["resume_inputs"].items()
        if (out["inputs"][key].get("status") != "unknown" and
            out["inputs"][key] != value and key != "artifacts")
    )
    return complete_manifest(out)


def trial_manifest(base: dict, result: dict, *, root: Path | str) -> dict:
    out = deepcopy(base)
    out["scope"] = "trial"
    # The latest preceding stage snapshot is the actual trial input evidence;
    # result artifacts are captured separately as post-effect observations.
    out["inputs"].update(deepcopy(base.get("resume_inputs") or {}))
    out = refresh_manifest(out, result, root=root)
    out["output_artifacts"] = deepcopy(out["resume_inputs"]["artifacts"])
    identity = out.setdefault("identity", {})
    trial_id = _label(result.get("experiment_id") or result.get("trial_id"))
    if trial_id:
        identity["trial_id"] = trial_id
    provenance = result.get("provenance") if isinstance(result.get("provenance"), dict) else {}
    worker = {}
    for key in ("worker_id", "worker_source_sha256", "container_digest", "provider_version"):
        label = _label(provenance.get(key))
        if label:
            worker[key] = label
    if worker:
        out["inputs"]["worker"] = declared(worker)
    return complete_manifest(out)
