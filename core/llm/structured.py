"""Strict, bounded structured responses for evidence-bearing profiles."""
import json
import re

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class Proposal(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    hypothesis: str = Field(min_length=1)
    hyperparameters: dict
    success_criterion: str = Field(min_length=1)


def strict_json(response, schema):
    meta = getattr(response, "response_metadata", {}) or {}
    if meta.get("stop_reason") == "max_tokens" or meta.get("finish_reason") == "length":
        raise ValueError("Response truncated by provider")
    content = response.content.strip()
    match = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", content, re.S)
    value = json.loads(match.group(1) if match else content)
    return TypeAdapter(schema).validate_python(value, strict=True)


def invoke_proposals(llm, messages, max_attempts=2):
    from langchain_core.messages import HumanMessage
    for attempt in range(max_attempts):
        response = llm.invoke(messages)
        try:
            items = strict_json(response, list[Proposal])
            if not 1 <= len(items) <= 2 or len({x.name.strip().casefold() for x in items}) != len(items):
                raise ValueError("Expected one or two uniquely named proposals")
            return [item.model_dump() for item in items]
        except (ValueError, TypeError, AttributeError) as exc:
            if attempt + 1 == max_attempts:
                raise
            messages = [*messages, HumanMessage(content=f"Invalid response: {exc}. Return complete JSON matching the requested schema.")]


class Idea(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    hypothesis: str = Field(min_length=1)
    rationale: str = Field(min_length=1)


class Plan(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)
    proposal_name: str
    class_name: str
    base_class: str
    main_method: str
    method_steps: list
    imports_needed: list


class NextStep(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)
    title: str
    suggested_direction: str
    rationale: str
    priority: int


class Evaluation(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)
    summary: str
    best_experiment: str | dict | None
    findings: list
    limitations: list
    recommendations: list


STEP_SCHEMAS = {"ideate": list[Idea], "refine": list[Idea], "plan_implementation": list[Plan],
                "evaluate": Evaluation, "propose_next_steps": list[NextStep]}
