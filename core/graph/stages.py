"""Profile-local stage registry. Extensions return data in their own namespace only."""
from dataclasses import dataclass
from copy import deepcopy
import hashlib
from pathlib import Path
import re
from typing import Any, Callable

from researcher import Plugin, validate_provider, CampaignJournal
from researcher.sdk import encode
from researcher.contracts import ContractError
from core.graph.state import ResearchState

_ID = re.compile(r"[a-z][a-z0-9_]*\Z")
_RESERVED = {"checkpoint_run_id", "checkpoint_parent_run_id", "checkpoint_origin_run_id",
             "checkpoint_stage_attempt_id", "pipeline_outcome", "extensions", "extension_metadata",
             "completed_stages", "resume_completed_stages", "stage_visits", "reproducibility_manifest", "trial_reproducibility"}
_JSON_TYPES = {"object": (dict,), "array": (list,), "string": (str,), "integer": (int,),
               "number": (int, float), "boolean": (bool,), "null": (type(None),)}
_MAX_ATTEMPTS = 5


def _names(config, key, label, *, required=False):
    raw = config.get(key, [])
    if not isinstance(raw, list) or (required and not raw) or not all(isinstance(x, str) and _ID.fullmatch(x) for x in raw) or len(set(raw)) != len(raw):
        raise ContractError(f"{label}.{key}: expected unique {'nonempty ' if required else ''}identifier list")
    return tuple(raw)


def _json_keys(value):
    if isinstance(value, dict):
        if any(not isinstance(k, str) for k in value):
            raise TypeError("JSON object keys must be strings")
        for item in value.values():
            _json_keys(item)
    elif isinstance(value, list):
        for item in value:
            _json_keys(item)


@dataclass(frozen=True)
class StageTransition:
    """A bounded, forward-only branch whose predicate is one declared boolean."""
    on: str
    when_true: str
    when_false: str

    @classmethod
    def parse(cls, raw, outputs, types, label):
        if (not isinstance(raw, dict) or set(raw) != {"on", "when_true", "when_false"}
                or not all(isinstance(value, str) for value in raw.values())):
            raise ContractError(f"{label}.transition: expected on, when_true, when_false strings")
        if raw["on"] not in outputs or types.get(raw["on"]) != "boolean":
            raise ContractError(f"{label}.transition.on: must be a required boolean output")
        for target in (raw["when_true"], raw["when_false"]):
            if target not in ("$next", "$end") and not _ID.fullmatch(target):
                raise ContractError(f"{label}.transition: invalid target {target!r}")
        return cls(**raw)

    def select(self, result):
        return self.when_true if result[self.on] else self.when_false


def _evidence(raw, declared, types, label):
    if not isinstance(raw, dict) or set(raw) - declared:
        raise ContractError(f"{label}.evidence: expected metadata keyed by declared outputs")
    for key, item in raw.items():
        if (not isinstance(item, dict) or set(item) - {"kind", "description", "unit", "objective"}
                or item.get("kind") not in ("metric", "artifact", "summary", "data")
                or not isinstance(item.get("description"), str) or not item["description"].strip()):
            raise ContractError(f"{label}.evidence.{key}: expected kind and nonempty description")
        if item["kind"] == "metric":
            if types.get(key) not in ("integer", "number"):
                raise ContractError(f"{label}.evidence.{key}: metric requires numeric output_type")
            if "objective" in item and item["objective"] not in ("maximize", "minimize"):
                raise ContractError(f"{label}.evidence.{key}: unsupported metric objective")
            if "unit" in item and (not isinstance(item["unit"], str) or not item["unit"].strip()):
                raise ContractError(f"{label}.evidence.{key}: unit must be nonempty")
        elif "objective" in item or "unit" in item:
            raise ContractError(f"{label}.evidence.{key}: unit/objective are metric metadata")
        if item["kind"] == "artifact" and types.get(key) not in ("object", "string"):
            raise ContractError(f"{label}.evidence.{key}: artifact requires object or string output_type")
        if item["kind"] == "summary" and types.get(key) != "string":
            raise ContractError(f"{label}.evidence.{key}: summary requires string output_type")
    return deepcopy(raw)


@dataclass(frozen=True)
class StageDefinition:
    id: str
    manifest: str
    method: str
    reads: tuple[str, ...]
    outputs: tuple[str, ...]
    optional_outputs: tuple[str, ...]
    after: tuple[str, ...]
    consumes: tuple[str, ...]
    config: dict[str, Any]
    output_types: dict[str, str]
    transition: StageTransition | None = None
    retry_attempts: int | None = None
    timeout: int | None = None
    evidence: dict[str, Any] | None = None

    @classmethod
    def parse(cls, stage_id, config):
        label = f"pipeline.extensions.{stage_id}"
        if not isinstance(stage_id, str) or not _ID.fullmatch(stage_id) or stage_id in ("researcher_begin_run", "director", "loop_complete", "loop_failed", "run_start"):
            raise ContractError(f"{label}: invalid stage identifier")
        if not isinstance(config, dict) or config.get("api") != "researcher/stage/1":
            raise ContractError(f"{label}: expected researcher/stage/1 declaration")
        allowed = {"api", "manifest", "method", "reads", "outputs", "optional_outputs", "after",
                   "consumes", "config", "output_types", "transition", "retry", "timeout", "evidence"}
        unknown = set(config) - allowed
        if unknown:
            raise ContractError(f"{label}: unknown fields {sorted(map(str, unknown))}")
        manifest = config.get("manifest")
        method = config.get("method")
        if not isinstance(manifest, str) or not manifest or not isinstance(method, str) or not method:
            raise ContractError(f"{label}: manifest path and method are required")
        provider = validate_provider(manifest, required_methods=(method,))
        reads = _names(config, "reads", label)
        if set(reads) - (set(ResearchState.__annotations__) - _RESERVED):
            raise ContractError(f"{label}.reads: unknown or framework-owned state keys")
        outputs = _names(config, "outputs", label, required=True)
        optional = _names(config, "optional_outputs", label)
        declared = set(outputs) | set(optional)
        if set(outputs) & set(optional):
            raise ContractError(f"{label}: outputs and optional_outputs must be disjoint")
        types = config.get("output_types", {})
        if not isinstance(types, dict) or set(types) - declared or any(not isinstance(t, str) or t not in _JSON_TYPES for t in types.values()):
            raise ContractError(f"{label}.output_types: expected declared output names mapped to JSON types")
        after = _names(config, "after", label)
        consumes = _names(config, "consumes", label)
        values = config.get("config", {})
        if not isinstance(values, dict):
            raise ContractError(f"{label}.config: expected JSON object")
        try:
            _json_keys(values)
            encode(values)
        except (TypeError, ValueError) as exc:
            raise ContractError(f"{label}.config: expected finite JSON data") from exc
        transition = StageTransition.parse(config["transition"], outputs, types, label) if "transition" in config else None
        retry_attempts = None
        if "retry" in config:
            retry = config["retry"]
            if (not isinstance(retry, dict) or set(retry) != {"max_attempts", "on"}
                    or type(retry["max_attempts"]) is not int or not 1 <= retry["max_attempts"] <= _MAX_ATTEMPTS
                    or retry["on"] != "explicit_no_effect"):
                raise ContractError(f"{label}.retry: expected max_attempts 1..{_MAX_ATTEMPTS} and on=explicit_no_effect")
            retry_attempts = retry["max_attempts"]
        timeout = config.get("timeout")
        if "timeout" in config and (type(timeout) is not int or not 1 <= timeout <= provider.timeout):
            raise ContractError(f"{label}.timeout: expected integer seconds 1..{provider.timeout} (provider timeout)")
        evidence = _evidence(config["evidence"], declared, types, label) if "evidence" in config else None
        return cls(stage_id, manifest, method, reads, outputs, optional, after, consumes, deepcopy(values),
                   dict(types), transition, retry_attempts, timeout, evidence)

    @property
    def policy(self):
        """Only opt-in declarations change the legacy journal digest/envelope."""
        if self.transition is None and self.retry_attempts is None and self.timeout is None and self.evidence is None:
            return None
        payload = {"version": 1, "timeout": self.timeout, "retry_attempts": self.retry_attempts, "evidence": self.evidence}
        if self.transition:
            payload["transition"] = {"on": self.transition.on, "when_true": self.transition.when_true,
                                     "when_false": self.transition.when_false}
        return payload

    def _call(self, plugin, logical, selected):
        """Retries require a trusted explicit no-effect assertion, never an exception."""
        budget = self.retry_attempts or 1
        retries = []
        for attempt in range(1, budget + 1):
            context = {"run_id": logical, "stage": self.id, "idempotency_key": f"{logical}:{self.id}"}
            if self.retry_attempts is not None:
                context.update(attempt=attempt, max_attempts=budget)
            result = plugin.call(self.method, state=selected, config=self.config, context=context)
            if self.retry_attempts is not None and isinstance(result, dict) and "_stage_retry" in result:
                signal = result["_stage_retry"]
                if (set(result) != {"_stage_retry"} or not isinstance(signal, dict)
                        or set(signal) != {"no_effect", "reason"} or signal["no_effect"] is not True
                        or not isinstance(signal["reason"], str) or not signal["reason"].strip()
                        or len(signal["reason"]) > 256):
                    raise ContractError(f"Stage {self.id}: invalid explicit no-effect retry signal")
                retries.append(signal["reason"])
                continue
            self.validate_output(result)
            return {"outcome": "succeeded", "result": result, "attempts": attempt, "retry_reasons": retries}
        # Persist this terminal decision as evidence. Resume never silently renews
        # an exhausted budget, even though the provider stated there were no effects.
        return {"outcome": "retry_exhausted", "result": None, "attempts": budget, "retry_reasons": retries}

    def node(self, journal_folder: Path) -> Callable:
        plugin = Plugin(self.manifest)
        if not plugin.supports(self.method):
            raise ContractError(f"Stage {self.id}: provider no longer declares {self.method!r}")
        if self.timeout is not None:
            # The declaration may only tighten the preflighted provider deadline.
            if self.timeout > plugin.timeout:
                raise ContractError(f"Stage {self.id}: provider timeout changed after preflight")
            plugin.timeout = self.timeout

        def invoke(state, profile):
            missing = set(self.reads) - state.keys()
            if missing:
                raise ContractError(f"Stage {self.id}: missing declared reads {sorted(missing)}")
            completed = state.get("completed_stages") or []
            pending = set(self.after + self.consumes) - set(completed)
            if pending:
                raise ContractError(f"Stage {self.id}: prerequisites not completed {sorted(pending)}")
            prior = state.get("extensions", {})
            metadata = state.get("extension_metadata", {})
            for name, values in (("extensions", prior), ("extension_metadata", metadata)):
                if not isinstance(values, dict) or any(not isinstance(v, dict) for v in values.values()):
                    raise ContractError(f"Stage {self.id}: {name} state must be an object keyed by stage")
            absent = set(self.consumes) - prior.keys()
            if absent:
                raise ContractError(f"Stage {self.id}: missing extension evidence {sorted(absent)}")
            selected = {key: state[key] for key in self.reads}
            if self.consumes:
                selected["extensions"] = {key: prior[key] for key in self.consumes}
            # A committed result can be restored if graph persistence failed.
            logical = state.get("checkpoint_origin_run_id") or state.get("checkpoint_run_id")
            if not isinstance(logical, str) or not re.fullmatch(r"[a-f0-9]{32}", logical):
                raise ContractError(f"Stage {self.id}: missing valid framework run identity")
            db = journal_folder / "runs" / logical / "extension_journals" / (self.id + ".db")
            payload = [self.id, self.method, self.outputs, self.optional_outputs, self.output_types,
                       str(plugin.root), plugin.spec, self.config, selected]
            policy = self.policy
            if policy is not None:
                payload.append(policy)
            key = hashlib.sha256(encode(payload).encode()).hexdigest()
            with CampaignJournal(db).writer() as journal:
                completed_count, stored = journal.resume(key, {}, limit=1)
                if not completed_count:
                    journal.uncertain = True
                    report = self._call(plugin, logical, selected)
                    stored = report if policy is not None else report["result"]
                    journal.append(1, key, encode(stored))
            if policy is None:
                self.validate_output(stored)
                return {"extensions": {**prior, self.id: stored}}
            budget = self.retry_attempts or 1
            if (not isinstance(stored, dict) or set(stored) != {"outcome", "result", "attempts", "retry_reasons"}
                    or stored["outcome"] not in ("succeeded", "retry_exhausted")
                    or type(stored["attempts"]) is not int or not 1 <= stored["attempts"] <= budget
                    or not isinstance(stored["retry_reasons"], list)
                    or any(not isinstance(reason, str) or not reason.strip() or len(reason) > 256
                           for reason in stored["retry_reasons"])):
                raise ContractError(f"Stage {self.id}: invalid stored execution report")
            if stored["outcome"] == "retry_exhausted":
                if (stored["attempts"] != budget or len(stored["retry_reasons"]) != budget
                        or stored["result"] is not None):
                    raise ContractError(f"Stage {self.id}: invalid stored retry exhaustion report")
                raise ContractError(f"Stage {self.id}: explicit no-effect retry budget exhausted ({stored['attempts']} attempts)")
            if len(stored["retry_reasons"]) != stored["attempts"] - 1:
                raise ContractError(f"Stage {self.id}: invalid stored retry evidence")
            result = stored["result"]
            self.validate_output(result)
            report = {"attempts": stored["attempts"], "retry_reasons": stored["retry_reasons"],
                      "evidence": {key: item for key, item in (self.evidence or {}).items() if key in result}}
            if self.transition:
                report["route"] = self.transition.select(result)
            return {"extensions": {**prior, self.id: result},
                    "extension_metadata": {**metadata, self.id: report}}
        return invoke

    def validate_output(self, result):
        if not isinstance(result, dict):
            raise ContractError(f"Stage {self.id}: output must be an object")
        missing = set(self.outputs) - result.keys()
        extra = result.keys() - (set(self.outputs) | set(self.optional_outputs))
        if missing or extra:
            raise ContractError(f"Stage {self.id}: output contract mismatch; missing={sorted(missing)}, extra={sorted(extra)}")
        for key, expected in self.output_types.items():
            if key in result and type(result[key]) not in _JSON_TYPES[expected]:
                raise ContractError(f"Stage {self.id}: output {key!r} expected {expected}")


class StageRegistry:
    """Resolve selected profile definitions without mutating the built-in registry."""
    def __init__(self, profile, builtins):
        pipeline = profile.get("pipeline")
        if not isinstance(pipeline, dict):
            raise ContractError(f"Profile {profile.get('name')!r} has no pipeline.steps defined or invalid pipeline object")
        steps = pipeline.get("steps") or []
        if not isinstance(steps, list) or not steps or not all(isinstance(s, str) for s in steps):
            raise ContractError(f"Profile {profile.get('name')!r} has no pipeline.steps defined or invalid step list")
        if len(set(steps)) != len(steps):
            raise ContractError("pipeline.steps: duplicate stage IDs are not supported")
        config = pipeline.get("extensions", {})
        if not isinstance(config, dict):
            raise ContractError("pipeline.extensions must be an object")
        duplicate = set(config) & builtins.keys()
        if duplicate:
            raise ContractError(f"pipeline.extensions cannot replace built-in stages: {sorted(duplicate)}")
        unknown = [s for s in steps if s not in builtins and s not in config]
        if unknown:
            raise ContractError(f"Unknown step(s) in profile {profile.get('name')!r}: {unknown}. Available: {sorted(set(builtins) | set(config), key=str)}")
        self.steps = tuple(steps)
        self.definitions = {s: StageDefinition.parse(s, config[s]) for s in steps if s in config}
        if self.definitions and profile.get("scientific_research") and pipeline.get("custom_stage_supervision") is not True:
            raise ContractError("pipeline.custom_stage_supervision must be true for a supervisor that supports custom stage IDs")
        preceding = set()
        for step in steps:
            definition = self.definitions.get(step)
            if definition and (set(definition.after) - preceding or set(definition.consumes) - (preceding & self.definitions.keys())):
                raise ContractError(f"Stage {step}: after and consumes must name earlier configured stages")
            preceding.add(step)
        self._builtins = builtins
        self._validate_routes()

    def targets(self, step):
        """Map declared route labels onto actual successors (None means END)."""
        index = self.steps.index(step)
        successor = self.steps[index + 1] if index + 1 < len(self.steps) else None
        definition = self.definitions.get(step)
        if not definition or not definition.transition:
            return {"$next": successor}
        labels = dict.fromkeys((definition.transition.when_true, definition.transition.when_false))
        result = {}
        for target in labels:
            if target == "$end":
                result[target] = None
            elif target == "$next":
                result[target] = successor
            else:
                if target not in self.steps[index + 1:]:
                    raise ContractError(f"Stage {step}: transition target {target!r} must be a later stage (no cycles)")
                # Branches may bypass optional extension operations, not silently
                # evade framework scientific gates or legacy work.
                skipped = set(self.steps[index + 1:self.steps.index(target)])
                if skipped & self._builtins.keys():
                    raise ContractError(f"Stage {step}: transition cannot skip built-in stages")
                result[target] = target
        return result

    def _validate_routes(self):
        # Built-in retries are bounded, repeat their own stage, and don't alter
        # whether a predecessor is guaranteed on a continuing path.
        guaranteed = {self.steps[0]: set()}
        for step in self.steps:
            targets = self.targets(step)
            if step not in guaranteed:
                raise ContractError(f"Stage {step}: unreachable on all declared continuing paths")
            definition = self.definitions.get(step)
            if definition and set(definition.after + definition.consumes) - guaranteed[step]:
                raise ContractError(f"Stage {step}: prerequisites are not guaranteed on every transition path")
            through = guaranteed[step] | {step}
            for target in targets.values():
                if target is not None:
                    guaranteed[target] = guaranteed.get(target, through) & through

    def validate_resume(self, entry, state):
        """A custom branch's verified checkpoint may not bypass its own gate.

        Replay of the branch or an earlier stage is permitted (the journal
        revalidates the inputs). Continuing from its immediate successor must
        follow the stored route. Legacy unbranched checkpoints are unchanged.
        """
        if entry not in self.steps:
            return
        entry_index = self.steps.index(entry)
        resumed = bool(state.get("checkpoint_run_id"))
        completed = state.get("resume_completed_stages") or [] if resumed else []
        # Initial-state reads can be established by the scientific begin-loop
        # hook, but a completion ledger and earlier extension evidence cannot.
        # Validate those prerequisites before the hook or any worker is called.
        entry_definition = self.definitions.get(entry)
        if entry_definition:
            pending = set(entry_definition.after + entry_definition.consumes) - set(completed)
            if pending:
                raise ContractError(f"Stage {entry}: prerequisites not completed {sorted(pending)}")
            absent = set(entry_definition.consumes) - (state.get("extensions") or {}).keys()
            if absent:
                raise ContractError(f"Stage {entry}: missing extension evidence {sorted(absent)}")
        if not resumed:
            return
        reports = state.get("extension_metadata") or {}
        for branch in self.steps[:entry_index]:
            report = reports.get(branch, {})
            if "route" not in report:
                continue
            if branch not in completed:
                raise ContractError(f"Stage {branch}: checkpoint stage not complete; resume the branch before continuing")
            definition = self.definitions.get(branch)
            if not definition or not definition.transition:
                raise ContractError(f"Stage {branch}: checkpoint transition no longer declared")
            result = (state.get("extensions") or {}).get(branch)
            definition.validate_output(result)
            selected = definition.transition.select(result)
            successor = self.targets(branch).get(selected)
            # Preserve prior decisions even when a later run_start snapshot
            # has reset pipeline_outcome, or a later branch has been recorded.
            # An operator may replay any earlier stage, but cannot start in a
            # skipped interval or beyond an unexecuted selected successor.
            if (report["route"] != selected or successor is None
                    or entry_index < self.steps.index(successor)
                    or (entry != successor and successor not in completed)):
                raise ContractError(f"Stage {branch}: checkpoint transition does not authorize start node {entry!r}")

    def node(self, name, *, journal_folder):
        return self.definitions[name].node(journal_folder) if name in self.definitions else self._builtins[name]
