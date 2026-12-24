"""Profile-local stage registry. Extensions return data in their own namespace only."""
from dataclasses import dataclass
import json
import hashlib
from pathlib import Path
import re
from typing import Any, Callable

from researcher import Plugin, validate_provider, CampaignJournal
from researcher.sdk import encode
from researcher.contracts import ContractError
from core.graph.state import ResearchState

_ID = re.compile(r"[a-z][a-z0-9_]*\Z")
_RESERVED = {"checkpoint_run_id", "checkpoint_parent_run_id", "checkpoint_origin_run_id", "checkpoint_stage_attempt_id", "pipeline_outcome", "extensions", "completed_stages", "resume_completed_stages"}


def _names(config, key, label, *, required=False):
    raw = config.get(key, [])
    if not isinstance(raw, list) or (required and not raw) or not all(isinstance(x, str) and _ID.fullmatch(x) for x in raw) or len(set(raw)) != len(raw):
        raise ContractError(f"{label}.{key}: expected unique {'nonempty ' if required else ''}identifier list")
    return tuple(raw)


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

    @classmethod
    def parse(cls, stage_id, config):
        label=f"pipeline.extensions.{stage_id}"
        if not isinstance(stage_id, str) or not _ID.fullmatch(stage_id) or stage_id in ("researcher_begin_run","director","loop_complete","loop_failed","run_start"):
            raise ContractError(f"{label}: invalid stage identifier")
        if not isinstance(config, dict) or config.get("api") != "researcher/stage/1":
            raise ContractError(f"{label}: expected researcher/stage/1 declaration")
        allowed={"api","manifest","method","reads","outputs","optional_outputs","after","consumes","config","output_types"}
        unknown=set(config)-allowed
        if unknown:
            raise ContractError(f"{label}: unknown fields {sorted(unknown)}")
        manifest=config.get("manifest")
        method=config.get("method")
        if not isinstance(manifest,str) or not manifest or not isinstance(method,str) or not method:
            raise ContractError(f"{label}: manifest path and method are required")
        validate_provider(manifest, required_methods=(method,))
        reads=_names(config,"reads",label)
        if set(reads)- (set(ResearchState.__annotations__)-_RESERVED):
            raise ContractError(f"{label}.reads: unknown or framework-owned state keys")
        outputs=_names(config,"outputs",label,required=True)
        optional=_names(config,"optional_outputs",label)
        if set(outputs)&set(optional):
            raise ContractError(f"{label}: outputs and optional_outputs must be disjoint")
        types=config.get("output_types",{})
        known_types={"object","array","string","integer","number","boolean","null"}
        if not isinstance(types,dict) or set(types)-(set(outputs)|set(optional)) or any(not isinstance(t,str) or t not in known_types for t in types.values()):
            raise ContractError(f"{label}.output_types: expected declared output names mapped to JSON types")
        after=_names(config,"after",label)
        consumes=_names(config,"consumes",label)
        values=config.get("config",{})
        if not isinstance(values,dict):
            raise ContractError(f"{label}.config: expected JSON object")
        try:
            def json_keys(value):
                if isinstance(value,dict):
                    if any(not isinstance(k,str) for k in value):
                        raise TypeError("JSON object keys must be strings")
                    for item in value.values():json_keys(item)
                elif isinstance(value,list):
                    for item in value:json_keys(item)
            json_keys(values)
            encode(values)
        except (TypeError, ValueError) as exc:
            raise ContractError(f"{label}.config: expected finite JSON data") from exc
        return cls(stage_id,manifest,method,reads,outputs,optional,after,consumes,values,types)

    def node(self, journal_folder: Path) -> Callable:
        plugin=Plugin(self.manifest)
        def invoke(state, profile):
            missing=set(self.reads)-state.keys()
            if missing:
                raise ContractError(f"Stage {self.id}: missing declared reads {sorted(missing)}")
            completed=state.get("completed_stages") or []
            pending=set(self.after+self.consumes)-set(completed)
            if pending:
                raise ContractError(f"Stage {self.id}: prerequisites not completed {sorted(pending)}")
            prior=state.get("extensions", {})
            if not isinstance(prior,dict) or any(not isinstance(v,dict) for v in prior.values()):
                raise ContractError(f"Stage {self.id}: extensions state must be an object of stage outputs")
            absent=set(self.consumes)-prior.keys()
            if absent:
                raise ContractError(f"Stage {self.id}: missing extension evidence {sorted(absent)}")
            selected={key:state[key] for key in self.reads}
            if self.consumes:
                selected["extensions"]={key:prior[key] for key in self.consumes}
            # The parent checkpoint identifies a replay of the logical stage.
            # A committed provider result can be restored if graph persistence failed.
            logical=state.get("checkpoint_origin_run_id") or state.get("checkpoint_run_id")
            if not isinstance(logical,str) or not re.fullmatch(r"[a-f0-9]{32}",logical):
                raise ContractError(f"Stage {self.id}: missing valid framework run identity")
            db=journal_folder/"runs"/logical/"extension_journals"/(self.id+".db")
            key=hashlib.sha256(encode([self.id,self.method,self.outputs,self.optional_outputs,self.output_types,
                                       str(plugin.root),plugin.spec,self.config,selected]).encode()).hexdigest()
            with CampaignJournal(db).writer() as journal:
                completed_count, result = journal.resume(key, {}, limit=1)
                if not completed_count:
                    journal.uncertain=True
                    result=plugin.call(self.method,state=selected,config=self.config,context={
                        "run_id":logical,"stage":self.id,"idempotency_key":f"{logical}:{self.id}"})
                    self.validate_output(result)
                    journal.append(1,key,encode(result))
                else:
                    self.validate_output(result)
            return {"extensions":{**prior,self.id:result}}
        return invoke

    def validate_output(self, result):
        if not isinstance(result,dict):
            raise ContractError(f"Stage {self.id}: output must be an object")
        missing=set(self.outputs)-result.keys()
        extra=result.keys()-(set(self.outputs)|set(self.optional_outputs))
        if missing or extra:
            raise ContractError(f"Stage {self.id}: output contract mismatch; missing={sorted(missing)}, extra={sorted(extra)}")
        json_types={"object":(dict,),"array":(list,),"string":(str,),"integer":(int,),"number":(int,float),"boolean":(bool,),"null":(type(None),)}
        for key, expected in self.output_types.items():
            if key in result and type(result[key]) not in json_types[expected]:
                raise ContractError(f"Stage {self.id}: output {key!r} expected {expected}")


class StageRegistry:
    """Resolve selected profile definitions without mutating the built-in registry."""
    def __init__(self, profile, builtins):
        pipeline=profile.get("pipeline")
        if not isinstance(pipeline,dict):
            raise ContractError(f"Profile {profile.get('name')!r} has no pipeline.steps defined or invalid pipeline object")
        steps=pipeline.get("steps") or []
        if not isinstance(steps,list) or not steps or not all(isinstance(s,str) for s in steps):
            raise ContractError(f"Profile {profile.get('name')!r} has no pipeline.steps defined or invalid step list")
        if len(set(steps))!=len(steps):
            raise ContractError("pipeline.steps: duplicate stage IDs are not supported")
        config=pipeline.get("extensions",{})
        if not isinstance(config,dict):
            raise ContractError("pipeline.extensions must be an object")
        duplicate=set(config)&builtins.keys()
        if duplicate:
            raise ContractError(f"pipeline.extensions cannot replace built-in stages: {sorted(duplicate)}")
        unknown=[s for s in steps if s not in builtins and s not in config]
        if unknown:
            raise ContractError(f"Unknown step(s) in profile {profile.get('name')!r}: {unknown}. Available: {sorted(set(builtins)|set(config))}")
        self.steps=tuple(steps)
        self.definitions={s:StageDefinition.parse(s,config[s]) for s in steps if s in config}
        if self.definitions and profile.get("scientific_research") and pipeline.get("custom_stage_supervision") is not True:
            raise ContractError("pipeline.custom_stage_supervision must be true for a supervisor that supports custom stage IDs")
        preceding=set()
        for step in steps:
            definition=self.definitions.get(step)
            if definition and (set(definition.after)-preceding or set(definition.consumes)-(preceding & self.definitions.keys())):
                raise ContractError(f"Stage {step}: after and consumes must name earlier configured stages")
            preceding.add(step)
        self._builtins=builtins

    def node(self, name, *, journal_folder):
        return self.definitions[name].node(journal_folder) if name in self.definitions else self._builtins[name]
