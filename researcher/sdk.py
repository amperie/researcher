from researcher.storage import FileStore
import hashlib
import json
import os
from .journal import CampaignJournal
from ._provider_process import run_provider
from .contracts import (CampaignInfo, ContractError, JournalInfo, ProviderError,
                        ProviderManifest, StepInfo)
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterable, Iterator


def encode(data):
    return json.dumps(data, sort_keys=True, allow_nan=False)


class Plugin:
    """Explicitly trusted local executable. No module discovery or shell."""
    def __init__(self, manifest: str | os.PathLike[str]):
        path = Path(manifest).resolve(strict=True)
        self.root = path.parent
        self.spec = FileStore.load(path)
        self.manifest = ProviderManifest.parse(path, self.spec)
        self.command = [sys.executable if x == "{python}" else x for x in self.manifest.command]
        self.methods = frozenset(self.manifest.methods)
        self.timeout = self.manifest.timeout

    def supports(self, *methods: str) -> bool:
        return set(methods).issubset(self.methods)

    def call(self, method: str, **params: Any) -> Any:
        from .events import span, context
        from .execution.lineage import current_campaign
        from uuid import uuid4
        with span("provider." + str(method)[:96], campaign_id=context().get("campaign_id") or current_campaign(), call_id=uuid4().hex) as operation:
            result = self._call(method, **params)
            # Optional, explicitly measured provider usage. Unknown otherwise.
            usage = result.get("usage") if isinstance(result, dict) else None
            if isinstance(usage, dict):
                operation.complete(**{k: usage[k] for k in ("input_tokens", "output_tokens", "total_tokens") if k in usage})
            return result

    def _call(self, method: str, **params: Any) -> Any:
        if method not in self.methods:
            raise ContractError(f"{self.manifest.path}: Unknown method {method!r}; declared: {sorted(self.methods)}")
        request = dict(api="researcher/1", method=method, params=params)
        from .execution.lineage import current_campaign
        from .events import environment
        env = {**os.environ, "PYTHONIOENCODING":"utf-8", **environment()}
        if campaign_id := current_campaign():
            env.setdefault("RESEARCHER_CAMPAIGN_ID", campaign_id)
        encoded_request = encode(request)
        opted_in = self.manifest.view_contract == "researcher/view/1"
        try:
            if self.manifest.process_lifecycle == "managed":
                result = run_provider(self.command, cwd=self.root, request=encoded_request,
                                      timeout=self.timeout, env=env)
            else:
                # Preserve the original legacy direct subprocess contract,
                # including providers intentionally starting background work.
                result = subprocess.run(self.command, cwd=self.root, input=encoded_request,
                                        capture_output=True, encoding="utf-8", timeout=self.timeout,
                                        env=env)
        except UnicodeError as exc:
            if opted_in:
                from .presentation import ProviderOutputError
                raise ProviderOutputError(f"{method}: invalid UTF-8 response") from exc
            raise
        if result.returncode:
            raise ProviderError(f"{self.manifest.path}: {method} exited with {result.returncode}")
        try:
            reply = json.loads(result.stdout)
        except (ValueError, RecursionError) as exc:
            if opted_in:
                from .presentation import ProviderOutputError
                raise ProviderOutputError(f"{method}: expected one JSON response on stdout") from exc
            if isinstance(exc, json.JSONDecodeError):
                exc.add_note(f"{self.manifest.path}: method {method!r} must write one JSON response to stdout")
            raise
        if isinstance(reply, dict) and reply.get("api") == request["api"] and "error" in reply:
            raise ProviderError(f"{self.manifest.path}: {method} failed: {str(reply)[:500]}")
        if not isinstance(reply, dict) or reply.get("api") != request["api"] or "result" not in reply:
            if opted_in:
                from .presentation import ProviderOutputError
                raise ProviderOutputError(f"{method}: invalid response envelope")
            raise ProviderError(f"{self.manifest.path}: {method} failed: {str(reply)[:500]}")
        if opted_in:
            from .presentation import ProviderOutputError, validate_reply
            validated = validate_reply(method, reply["result"])
            try:
                encode(reply)
            except (ValueError, TypeError, RecursionError) as exc:
                raise ProviderOutputError(f"{method}: response must be finite JSON") from exc
            return validated
        encode(reply)
        return reply["result"]


def validate_provider(manifest: str | os.PathLike[str], *, required_methods: Iterable[str] | str=()) -> ProviderManifest:
    """Read-only manifest preflight; never starts an executable."""
    provider = Plugin(manifest)
    methods = (required_methods,) if isinstance(required_methods, str) else required_methods
    missing = sorted(set(methods) - provider.methods)
    if missing:
        raise ContractError(f"{provider.manifest.path}: missing required methods: {missing}")
    return ProviderManifest.parse(provider.manifest.path, provider.spec, strict=True)


def _load_campaign(campaign, *, strict=False):
    path = Path(campaign).resolve(strict=True)
    spec = FileStore.load(path)
    if not isinstance(spec, dict) or not isinstance(spec.get("initial", {}), dict):
        raise ContractError(f"{path}: Invalid campaign state; initial must be an object")
    manifests = spec.get("providers")
    if not isinstance(manifests, dict) or not manifests or not all(isinstance(v, str) and v for v in manifests.values()):
        raise ContractError(f"{path}: Invalid providers; expected name-to-manifest-path object")
    if spec.get("reproducibility_policy", "annotate") not in ("annotate", "strict"):
        raise ContractError(f"{path}: reproducibility_policy must be annotate or strict")
    if strict and any(not k.strip() for k in manifests):
        raise ContractError(f"{path}: providers: expected nonempty provider names")
    providers = {k: Plugin(path.parent / v) for k, v in manifests.items()}
    if strict:
        for provider in providers.values():
            ProviderManifest.parse(provider.manifest.path, provider.spec, strict=True)
    steps = spec.get("steps")
    if spec.get("api") != "researcher/1" or not isinstance(steps, list) or not steps:
        raise ContractError(f"{path}: Invalid campaign; expected researcher/1 and nonempty steps array")
    if 'hosts' in spec and not isinstance(spec['hosts'], str):
        raise ContractError(f"{path}: hosts must be a path to a host configuration")
    hosts = FileStore.load(path.parent/spec['hosts']) if 'hosts' in spec else {}
    if strict:
        if not isinstance(hosts, dict) or "controller" in hosts:
            raise ContractError(f"{path}: hosts configuration must be an object with nonreserved names")
        for name, host in hosts.items():
            if not isinstance(host, dict) or not isinstance(host.get("cwd"), str) or not host["cwd"]:
                raise ContractError(f"{path}: hosts.{name}.cwd: expected nonempty working directory")
            if "ssh" in host and any(not isinstance(host.get(k), str) or not host[k] for k in ("ssh", "identity", "python")):
                raise ContractError(f"{path}: hosts.{name}: SSH requires ssh, identity, python strings")
    for i, step in enumerate(steps):
        at = f"{path}: steps[{i}]"
        if (not isinstance(step, dict) or not isinstance(step.get("provider"), str)
                or step["provider"] not in providers or not isinstance(step.get("method"), str)
                or ("reduce" in step and not isinstance(step["reduce"], str))):
            raise ContractError(f"{at}: Invalid campaign step; declare a known provider and string method")
        if 'reduce' in step and (not hosts or step['reduce'] not in providers[step['provider']].methods):
            raise ContractError(f"{at}: Missing hosts or reducer {step['reduce']!r}")
        if step["method"] not in providers[step["provider"]].methods:
            raise ContractError(f"{at}: Unavailable campaign method {step['method']!r} on {step['provider']!r}")
        if strict and not isinstance(step.get("config", {}), dict):
            raise ContractError(f"{at}.config: expected object for a new provider")
    key = hashlib.sha256(encode([spec, *([hosts] if hosts else []), {k: [str(p.root), p.spec] for k,p in providers.items()}]).encode()).hexdigest()
    info = CampaignInfo(path, key, tuple((k,p.manifest) for k,p in providers.items()),
                        tuple(StepInfo(step["provider"], step["method"], step.get("reduce")) for step in steps), bool(hosts))
    return spec, providers, steps, hosts, info


def inspect_campaign(campaign: str | os.PathLike[str], *, strict: bool=False) -> CampaignInfo:
    """Validate campaign references and discover methods without running providers or creating a journal."""
    return _load_campaign(campaign, strict=strict)[-1]


def _journal_path(db):
    from .storage import runtime_path
    target = runtime_path(db)
    if target.resolve() != Path(db).resolve() and Path(db).is_file():
        raise RuntimeError("Existing journal pending migration. Finish migration before resuming.")
    return target


def inspect_journal(db: str | os.PathLike[str]) -> JournalInfo:
    """Read completed progress and pending reservation from one database snapshot."""
    path = _journal_path(db)
    if not path.is_file():
        raise FileNotFoundError(f"Journal not found: {path}. Run a campaign first.")
    completed, state, pending = CampaignJournal(path).snapshot()
    return JournalInfo(path, completed, state, pending)


def journal_steps(db: str | os.PathLike[str]) -> Iterator[tuple[int, dict[str, Any]]]:
    """Yield committed step numbers and decoded state snapshots (including _view)."""
    path = _journal_path(db)
    if not path.is_file():
        raise FileNotFoundError(f"Journal not found: {path}. Run a campaign first.")
    yield from CampaignJournal(path).steps()


def journal_reproducibility(db: str | os.PathLike[str]) -> list[dict[str, Any]]:
    """Inspect separately persisted reproducibility attempts without changing v1 state."""
    path = _journal_path(db)
    if not path.is_file():
        raise FileNotFoundError(f"Journal not found: {path}. Run a campaign first.")
    return CampaignJournal(path).reproducibility()


def run(campaign: str | os.PathLike[str], db: str | os.PathLike[str], *, limit: int | None=None) -> dict[str, Any]:
    """Execute or resume a trusted campaign. Each step returns a JSON state patch."""
    if limit is not None and (type(limit) is not int or limit < 0):
        raise ValueError("Invalid step limit")
    spec, providers, steps, hosts, info = _load_campaign(campaign)
    from .reproducibility import capture_manifest, provider_evidence, refresh_manifest, trial_manifest, planned_config_evidence, complete_manifest
    from .events import scope
    key = info.key
    policy = spec.get("reproducibility_policy", "annotate")
    if policy not in ("annotate", "strict"):
        raise ContractError("reproducibility_policy must be annotate or strict")
    db = _journal_path(db)
    with CampaignJournal(db).writer() as journal:
        run_identifier = journal.run_id()
        extra = {"run_id": run_identifier} if hosts else {}
        while True:
            stop_after = len(steps) if limit is None else min(limit, len(steps))
            i, state = journal.resume(key, spec.get("initial", {}), limit=stop_after)
            if i == len(steps) or (limit is not None and i >= limit):
                return state
            step = steps[i]
            state = dict(state)
            state.pop("_view", None)
            provider = providers[step["provider"]]
            manifest = capture_manifest(
                scope="campaign_step", config={"campaign": spec, "hosts": hosts}, root=info.path.parent,
                providers={name: provider_evidence(item.spec, item.root) for name, item in providers.items()},
                state={**state, "execution_config": {
                    **(state["execution_config"] if isinstance(state.get("execution_config"), dict) else {}),
                    **(step["config"] if isinstance(step.get("config"), dict) else {})}},
                protocol=spec.get("evaluation"), remote=bool(hosts))
            manifest["inputs"]["configuration"]["value"]["planned_files"] = planned_config_evidence(
                steps, root=info.path.parent)
            complete_manifest(manifest)
            manifest["identity"] = {"run_id": run_identifier, "step": i + 1,
                                    "attempt_id": journal.reservation_id}
            manifest = journal.record_manifest(i + 1, key, manifest, policy=policy)
            with scope(campaign_id=key, run_id=run_identifier, stage=f"step-{i+1}",
                       attempt_id=journal.reservation_id):
                try:
                    patch = provider.call(step["method"], state=state,
                        config=step.get("config", {}), step=i, campaign=key,**extra)
                except subprocess.TimeoutExpired:
                    # A lost response can hide an already-completed external effect.
                    journal.uncertain = True
                    raise
                except Exception as exc:
                    # Existing v1 providers may correct reported failures and resume.
                    # New providers can require explicit reconciliation on any failure.
                    journal.uncertain = provider.spec.get("recovery_policy") == "reconcile" or getattr(exc, "uncertain", False)
                    raise
                # Any failure after a successful call is an ambiguous commit, not a
                # license to run the provider again.
                journal.uncertain = True
                if 'reduce' in step:
                    from .execution.batch import dispatch
                    folder=Path(str(db)+'.jobs')/extra['run_id']/str(i)
                    outputs=dispatch(folder,hosts,patch['jobs'],campaign_id=extra['run_id'])
                    patch=provider.call(step['reduce'],state=state,config=step.get('config',{}),
                        step=i,campaign=key,outputs=outputs,**extra)
                if not isinstance(patch, dict):
                    raise TypeError("Step must return an object")
                result = {**state, **patch}
                trial_results = patch.get("experiment_results")
                if not isinstance(trial_results, list):
                    view = patch.get("_view") or {}
                    trial_results = [patch] if isinstance(view, dict) and isinstance(view.get("metrics"), dict) else []
                trials = [trial_manifest(manifest, item, root=info.path.parent)
                          for item in trial_results if isinstance(item, dict)]
                finished = refresh_manifest(manifest, result, root=info.path.parent)
                # A planned input file may legitimately be generated by an
                # earlier step. Preserve the pre-effect capture and record the
                # post-effect baseline for future resume checks.
                from copy import deepcopy
                finished["resume_configuration"] = deepcopy(manifest["inputs"]["configuration"])
                finished["resume_configuration"]["value"]["planned_files"] = planned_config_evidence(
                    steps, root=info.path.parent)
                if finished["resume_configuration"] != manifest["inputs"]["configuration"]:
                    finished["input_changes_during_effect"] = sorted(set(finished["input_changes_during_effect"]) | {"configuration"})
                journal.append(i+1, key, encode(result), manifest=finished, trials=trials)
