"""Plan implementation step - produce a structured implementation plan per proposal.

Does NOT generate code. Produces a JSON plan that the implement step will use.

Reads:
    state['proposals']

Writes:
    state['implementation_plans']
"""
from __future__ import annotations

import json
import keyword

from langchain_core.messages import HumanMessage, SystemMessage

from core.graph.nodes.memory import persist_memory_records_for_state
from core.graph.state import ResearchState
from core.llm.factory import get_llm
from core.utils.logger import get_logger
from core.utils.profile_loader import get_prompt

log = get_logger(__name__)


def plan_implementation_node(state: ResearchState, profile: dict) -> dict:
    proposals = state.get("proposals") or []
    proposal_seed_notes = str(state.get("proposal_seed_planning_notes") or "").strip()

    if not proposals:
        log.warning("plan_implementation_node | No proposals in state")
        return {"implementation_plans": []}

    system_prompt = get_prompt(profile, "plan_implementation")
    attempt = state.get("planning_attempt", 0) + 1
    system_prompt += (" Return only a complete JSON array, one concise object per proposal in order. "
                      "Use exact proposal_name and unique class_name. No code, long examples or copied proposals.")
    if state.get("planning_error"):
        system_prompt += f" Regenerate the whole array. Correct this failure: {state['planning_error'][:350]}"

    base_class_docs = _base_class_context(profile)
    scan_constraints = _scan_constraints_context(profile)
    implementation_examples = _load_implementation_examples(profile)

    user_content = (
        f"Available base classes:\n{base_class_docs}\n\n"
        f"Scan field constraints:\n{scan_constraints}\n"
        f"Reference implementation examples:\n{implementation_examples}\n\n"
        f"{f'Operator proposal-seed notes:\n{proposal_seed_notes}\n\n' if proposal_seed_notes else ''}"
        f"Proposal execution context:\n{_proposal_execution_context(proposals)}\n\n"
        f"Proposals to plan:\n{json.dumps(proposals, indent=2)}"
    )

    log.info("plan_implementation_node | Planning %d proposals", len(proposals))
    try:
        resp = get_llm("plan_implementation", profile).invoke([
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_content),
        ])
        text = resp.content.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
        raw = json.loads(text)
        if not isinstance(raw, list) or len(raw) != len(proposals):
            raise ValueError("Expected one plan per proposal")
        rules = profile.get("planning", {})
        if rules and any(not isinstance(x, dict) or not x.get("proposal_name") or not x.get("class_name") for x in raw):
            raise ValueError("Each plan must explicitly name its proposal and class")
        plans, errors = _normalize_implementation_plans(raw, proposals)
        if errors or [p["proposal_name"] for p in plans] != [p["name"] for p in proposals]:
            raise ValueError("Plan entries must match the proposals in order")
        validate_implementation_plans(plans, rules)
        log.info("Validated %d plans on attempt %d", len(plans), attempt)
    except Exception as exc:
        log.warning("Planning attempt %d failed: %s", attempt, exc)
        delta = {"implementation_plans": [], "planning_attempt": attempt, "planning_error": str(exc) or type(exc).__name__}
        if attempt >= 3:
            delta["errors"] = [*(state.get("errors") or []), f"plan_implementation failed: {exc}"]
        return delta

    delta = {"implementation_plans": plans, "planning_attempt": 0, "planning_error": ""}
    try:
        persist_memory_records_for_state(profile, {**state, **delta})
    except Exception as exc:
        log.warning("plan_implementation_node | Memory persistence failed: %s", exc)
        delta["errors"] = list(delta.get("errors") or (state.get("errors") or [])) + [f"plan_implementation: memory persistence failed: {exc}"]
    return delta


def _base_class_context(profile: dict) -> str:
    base_classes = profile.get("base_classes") or []
    return "\n\n".join(
        (
            f"Base class: {bc['name']}\n"
            f"Module: {bc.get('module', 'n/a')}\n"
            f"Description: {bc.get('description', '')}\n"
            f"Interface excerpt:\n{_truncate_text(bc.get('key_interface', ''), 2200)}"
        )
        for bc in base_classes
    )


def _scan_constraints_context(profile: dict) -> str:
    datasets = profile.get("datasets") or []
    return "\n".join(
        (
            f"Dataset '{ds['name']}':\n"
            f"  Guaranteed: {(ds.get('available_scan_fields') or {}).get('guaranteed', [])}\n"
            f"  NOT available: {(ds.get('available_scan_fields') or {}).get('not_available', [])}"
        )
        for ds in datasets
    )


def _load_implementation_examples(profile: dict) -> str:
    examples = profile.get("implementation_examples") or []
    if not examples:
        return "(none)"

    rendered: list[str] = []
    for example in examples:
        path = example.get("path", "")
        purpose = example.get("purpose", "")
        rendered.append(f"Example path: {path}\nPurpose: {purpose}")
    return "\n\n".join(rendered)


def _proposal_execution_context(proposals: list[dict]) -> str:
    if not any(k in p for p in proposals for k in ("symbol", "symbols", "universe", "timeframe")):
        return "Use the supplied proposal and its declared parameters."
    summarized: list[dict] = []
    for proposal in proposals:
        if not isinstance(proposal, dict):
            continue
        symbol = proposal.get("symbol")
        symbols = proposal.get("symbols")
        universe = proposal.get("universe")
        if isinstance(symbols, str):
            symbols = [symbols]
        elif isinstance(symbols, (tuple, set)):
            symbols = list(symbols)
        if isinstance(universe, str):
            universe = [universe]
        elif isinstance(universe, (tuple, set)):
            universe = list(universe)
        expected_symbols: list[str] = []
        if symbol:
            expected_symbols.append(str(symbol))
        if isinstance(symbols, list):
            expected_symbols.extend(str(item) for item in symbols if item)
        if isinstance(universe, list):
            expected_symbols.extend(str(item) for item in universe if item)
        summarized.append({
            "proposal_name": proposal.get("name"),
            "symbol": symbol,
            "symbols": symbols,
            "universe": universe,
            "expected_symbols": list(dict.fromkeys(expected_symbols)),
            "timeframe": proposal.get("timeframe"),
            "data_source": proposal.get("data_source"),
            "mode": proposal.get("mode"),
        })
    guidance = {
        "guidance": [
            "Preserve proposal flexibility: fixed-symbol strategies are allowed when explicitly requested by the proposal.",
            "Plans must state where expected symbols come from, preferably cfg['symbol'], cfg['symbols'], or the declared proposal universe.",
            "Plans should avoid hardcoded ticker literals unless the proposal explicitly fixes them.",
            "Do not reproduce logic already provided by Algorithm or Portfolio base classes.",
        ],
        "proposals": summarized,
    }
    return json.dumps(guidance, indent=2)


def _truncate_text(value: str, limit: int) -> str:
    text = str(value or "")
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _normalize_implementation_plans(
    raw_plans: list,
    proposals: list[dict],
) -> tuple[list[dict], list[str]]:
    proposal_names = [str(item.get("name") or "") for item in proposals if isinstance(item, dict)]
    normalized: list[dict] = []
    errors: list[str] = []

    for idx, item in enumerate(raw_plans):
        if isinstance(item, dict):
            plan = dict(item)
            if not plan.get("proposal_name") and idx < len(proposal_names) and proposal_names[idx]:
                plan["proposal_name"] = proposal_names[idx]
            if not plan.get("class_name"):
                seed_name = str(plan.get("proposal_name") or (proposal_names[idx] if idx < len(proposal_names) else "") or "GeneratedPlan")
                plan["class_name"] = _default_class_name(seed_name)
            normalized.append(plan)
            continue

        if isinstance(item, str) and item.strip():
            parsed = _coerce_plan_string(item)
            if isinstance(parsed, dict):
                plan = dict(parsed)
                if not plan.get("proposal_name") and idx < len(proposal_names) and proposal_names[idx]:
                    plan["proposal_name"] = proposal_names[idx]
                if not plan.get("class_name"):
                    seed_name = str(plan.get("proposal_name") or (proposal_names[idx] if idx < len(proposal_names) else "") or "GeneratedPlan")
                    plan["class_name"] = _default_class_name(seed_name)
                normalized.append(plan)
                continue
            proposal_name = proposal_names[idx] if idx < len(proposal_names) and proposal_names[idx] else f"proposal_{idx + 1}"
            errors.append(
                f"plan_implementation: dropped malformed plan entry for {proposal_name}: expected object, got string"
            )
            continue

        errors.append(
            f"plan_implementation: dropped malformed plan entry at index {idx}: expected object, got {type(item).__name__}"
        )

    if not normalized and raw_plans:
        errors.append("plan_implementation: no valid implementation-plan objects were returned by the LLM")
    return normalized, errors


def _coerce_plan_string(value: str) -> dict | None:
    text = str(value or "").strip()
    if not text:
        return None

    candidates = [text]
    if text.startswith("```"):
        stripped = text.strip("`").strip()
        if "\n" in stripped:
            _, _, remainder = stripped.partition("\n")
            candidates.append(remainder.strip())

    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except Exception:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def _default_class_name(proposal_name: str) -> str:
    text = "".join(ch if ch.isalnum() else " " for ch in str(proposal_name))
    parts = [part for part in text.split() if part]
    if not parts:
        return "GeneratedPlan"
    return "".join(part[:1].upper() + part[1:] for part in parts)


def validate_implementation_plans(plans, rules):
    if len({p["class_name"] for p in plans}) != len(plans):
        raise ValueError("Duplicate class names")
    for plan in plans:
        if not plan["class_name"].isidentifier() or keyword.iskeyword(plan["class_name"]):
            raise ValueError("Expected a valid class name")
        if len(json.dumps(plan, ensure_ascii=False)) > rules.get("max_plan_chars", 12000):
            raise ValueError("Plan too long. Summarize steps and reference existing parameters")
        for key in rules.get("required_fields", []):
            if key not in plan or plan[key] is None or plan[key] == "":
                raise ValueError(f"Missing plan field {key}")
        if "imports_needed" in rules.get("required_fields", []) and not isinstance(plan["imports_needed"], list):
            raise ValueError("imports_needed must be a list")
        if "method_steps" in rules.get("required_fields", []):
            steps = plan["method_steps"]
            if not isinstance(steps, list) or not 1 <= len(steps) <= 10 or not all(
                    isinstance(x, str) and x.strip() for x in steps):
                raise ValueError("Use up to ten short method_steps strings")
