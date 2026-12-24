"""Canonical application orchestration; no dependency on CLI or web entry points."""
from __future__ import annotations
from typing import Any, Callable
from copy import deepcopy
from uuid import uuid4

from core.graph.builder import pipeline_steps, _write_state_snapshot
from configs.config import dev_path
from core.reporting import print_results as default_reporter
from core.utils.logger import get_logger
from core.utils import terminal_progress

log = get_logger(__name__)


def write_state_snapshot(profile_name: str, stage: str, state: dict) -> None:
    _write_state_snapshot(profile_name, stage, state)


def build_initial_state(
    profile_name: str,
    direction: str,
    seed: dict[str, Any],
    *,
    continue_loop: bool,
    extra_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    root_run_family_id = str(seed.get("root_run_family_id") or f"{profile_name}:{uuid4()}")
    root_research_direction = str(seed.get("root_research_direction") or direction)
    initial_state: dict[str, Any] = {
        "profile_name": profile_name,
        "research_direction": direction,
        "continue_loop": continue_loop,
        "root_run_family_id": root_run_family_id,
        "root_research_direction": root_research_direction,
        "errors": [],
    }
    for key, value in seed.items():
        if key in {"profile_name", "research_direction", "continue_loop", "root_run_family_id", "root_research_direction"}:
            continue
        if value not in (None, "", [], {}):
            initial_state[key] = value
    for key in (
        "source_next_step_record_id",
        "source_next_step_title",
        "source_proposal_seed_record_id",
        "source_proposal_seed_title",
        "proposal_seed_planning_notes",
        "campaign_id",
        "campaign_title",
        "campaign_variant_id",
        "campaign_variant_title",
        "campaign_variant_index",
        "campaign_size",
    ):
        if seed.get(key) not in (None, "", 0):
            initial_state[key] = seed[key]
    if extra_state:
        for key, value in extra_state.items():
            if value not in (None, "", 0):
                initial_state[key] = value
    return initial_state


def run_pipeline_graph(
    profile_name: str,
    profile: dict[str, Any],
    *,
    initial_state: dict[str, Any],
    start_node: str,
    print_results: bool = True,
    write_snapshot: Callable = write_state_snapshot,
    reporter: Callable = default_reporter,
) -> dict[str, Any]:
    from core.graph.builder import build_graph

    # Static preflight before any scientific-provider callback.
    steps = pipeline_steps(profile)
    graph = build_graph(profile, start_node=start_node, resume_state=initial_state)
    if profile.get("scientific_research"):
        from core.plugins.loader import load_adapter
        begin_loop = load_adapter(profile).begin_loop
        owned_fields = ("checkpoint_run_id", "checkpoint_origin_run_id", "resume_completed_stages", "completed_stages",
                        "pipeline_outcome", "extensions", "extension_metadata", "stage_visits", "reproducibility_manifest", "trial_reproducibility")
        owned = {k:deepcopy(initial_state[k]) for k in owned_fields if k in initial_state}
        initial_state = begin_loop(profile, initial_state)
        for k in owned_fields:
            if k in owned:
                initial_state[k] = owned[k]
            else:
                initial_state.pop(k, None)
    if start_node in steps:
        steps = steps[steps.index(start_node):]
    final_step = steps[-1]
    terminal_progress.configure_pipeline(steps)
    log.info(
        "Invoking pipeline graph profile=%r start_node=%r direction=%r family=%r campaign=%r",
        profile_name,
        start_node,
        initial_state.get("research_direction"),
        initial_state.get("root_run_family_id"),
        initial_state.get("campaign_id"),
    )
    try:
        from researcher.execution.lineage import campaign
        token = campaign.set(initial_state.get('campaign_id') or initial_state.get('root_run_family_id'))
        try:
            final_state = graph.invoke(initial_state)
        finally:
            campaign.reset(token)
        outcome = final_state.get("pipeline_outcome") or {}
        actual_step = outcome.get("last_stage", final_step)
        status = outcome.get("status", "completed")
        if profile.get("scientific_research"):
            save_snapshot = load_adapter(profile).save_snapshot
            callback_state = {**final_state, **{k:deepcopy(final_state[k]) for k in ("extensions","extension_metadata",
                              "stage_visits","pipeline_outcome","completed_stages","resume_completed_stages",
                              "reproducibility_manifest","trial_reproducibility") if k in final_state}}
            if status == "completed":
                final_state["scientific_state"] = save_snapshot(profile, callback_state, "loop_complete", terminal=True)
            else:
                # Keep the established terminal-failure callback for legacy providers.
                # The additive outcome differentiates stopped and partial from exceptions.
                final_state["scientific_state"] = save_snapshot(profile, callback_state, "loop_failed", terminal=True, failed=True)
        terminal_progress.finish_stage(actual_step, status=status if status != "completed" else "done")
        write_snapshot(profile_name, actual_step, final_state)
        return final_state
    except BaseException as exc:
        if profile.get("scientific_research") and initial_state.get("scientific_state"):
            try:
                save_snapshot = load_adapter(profile).save_snapshot
                save_snapshot(profile, {**initial_state, "errors": [str(exc)]}, "loop_failed", terminal=True, failed=True)
            except Exception:
                log.exception("Scientific state failure; local outbox retained")
        raise
    finally:
        terminal_progress.clear()
        if "final_state" in locals() and print_results:
            reporter(final_state, profile_name)




def next_step_seeds(profile_name: str, current_direction: str, state: dict[str, Any]) -> list[dict[str, str]]:
    from core.memory.defaults import next_step_record_id

    seeds = []
    for step in state.get("next_steps") or []:
        direction = str(step.get("suggested_direction") or step.get("title") or "").strip()
        if direction:
            seeds.append({
                "research_direction": direction,
                "source_next_step_record_id": next_step_record_id(profile_name, current_direction, step),
                "source_next_step_title": str(step.get("title") or step.get("suggested_direction") or "next_step").strip(),
            })
    return seeds


def next_loop_seed(profile_name, current_direction, state):
    seeds = next_step_seeds(profile_name, current_direction, state)
    return seeds[0] if seeds else None


def run_iterations(profile_name, profile, *, seed, start_node, run_mode,
                   campaign_state, run_graph=run_pipeline_graph,
                   reporter=default_reporter, write_snapshot=write_state_snapshot,
                   next_step_seeds=next_step_seeds, next_loop_seed=next_loop_seed,
                   emit=print):
    """Run a single research iteration, one follow-up set, or a directed loop.

    CLI compatibility callbacks may be injected without the application
    depending on an entry point.
    """
    seen_directions: set[str] = set()
    direction = str(seed["research_direction"])
    current_direction = direction
    pending_next_step_runs: list[dict[str, str]] = []
    seeded_followup_runs = False
    total_planned_runs: int | None = 1 if run_mode == "single" else None
    completed_runs = 0
    root_run_family_id = str(seed.get("root_run_family_id") or f"{profile_name}:{uuid4()}")
    root_research_direction = str(seed.get("root_research_direction") or direction)
    seed["root_run_family_id"] = root_run_family_id
    seed["root_research_direction"] = root_research_direction
    initial_state = build_initial_state(
        profile_name,
        current_direction,
        seed,
        continue_loop=(run_mode == "loop"),
        extra_state=campaign_state,
    )

    from core.plugins.loader import load_adapter

    can_start = None
    if profile.get("experiment_adapter"):
        can_start = getattr(load_adapter(profile), "can_start_iteration", None)
    while True:
        if can_start and (completed_runs or start_node == pipeline_steps(profile)[0]):
            if not can_start(profile, completed_runs):
                log.info("Stopping because the iteration or trial budget is exhausted.")
                break
        current_run_number = completed_runs + 1
        if total_planned_runs is not None:
            log.info(
                "Top-level run %d/%d starting direction=%r mode=%s",
                current_run_number,
                total_planned_runs,
                current_direction,
                run_mode,
            )
            emit(f"\n[{profile_name}] Top-level run {current_run_number}/{total_planned_runs}")
        else:
            log.info(
                "Top-level run %d starting direction=%r mode=%s",
                current_run_number,
                current_direction,
                run_mode,
            )
            emit(f"\n[{profile_name}] Top-level run {current_run_number}")
        emit(f"\n[{profile_name}] Researching: {current_direction!r}\n")
        try:
            final_state = run_graph(
                profile_name,
                profile,
                initial_state=initial_state,
                start_node=start_node,
                print_results=False,
            )
        except Exception:
            log.critical("Pipeline raised an unhandled exception", exc_info=True)
            raise

        reporter(final_state, profile_name)
        seen_directions.add(current_direction)
        completed_runs += 1

        if (final_state.get("pipeline_outcome") or {}).get("status") == "stopped":
            log.info("Stopping iteration loop at a declared pipeline stop.")
            # Legacy directed loops saved a director stop record. Retain the
            # observational contract without running a new model/provider.
            if run_mode == "loop" and profile.get("director", {}).get("enabled"):
                from core.graph.history import record
                decision = {"action": "stop", "reason": final_state["pipeline_outcome"].get("reason") or
                            "Pipeline stop", "actual_action": "stop"}
                observation = {**final_state, "director_decision": decision}
                write_snapshot(profile_name, "director", observation)
                record(dev_path("state", profile_name), "director", observation, {"director_decision": decision})
            break

        if run_mode == "single":
            break

        if run_mode == "next_steps_once":
            if not seeded_followup_runs:
                pending_next_step_runs = next_step_seeds(profile_name, current_direction, final_state)
                seeded_followup_runs = True
                if not pending_next_step_runs:
                    log.info("Stopping because no proposed next steps were returned.")
                    break
                pending_next_step_runs = [
                    seed for seed in pending_next_step_runs
                    if str(seed.get("research_direction") or "").strip() not in seen_directions
                ]
                if not pending_next_step_runs:
                    log.info("Stopping because all proposed next steps have already been seen.")
                    break
                total_planned_runs = 1 + len(pending_next_step_runs)
                log.info("Running %d proposed next step(s) once before stopping.", len(pending_next_step_runs))
            elif not pending_next_step_runs:
                log.info("Completed one-time follow-up run set; stopping without recursing into later next steps.")
                break
            next_seed = pending_next_step_runs.pop(0)
            next_direction = str(next_seed["research_direction"])
            if next_direction in seen_directions:
                log.info("Skipping one-time follow-up because direction was already seen: %r", next_direction)
                if pending_next_step_runs:
                    continue
                break
            log.info(
                "Running one-time follow-up next_step=%r next_direction=%r remaining=%d",
                next_seed.get("source_next_step_title"),
                next_direction,
                len(pending_next_step_runs),
            )
            current_direction = next_direction
            next_run_seed = {
                "research_direction": current_direction,
                "root_run_family_id": root_run_family_id,
                "root_research_direction": root_research_direction,
                "source_next_step_record_id": next_seed["source_next_step_record_id"],
                "source_next_step_title": next_seed["source_next_step_title"],
                **campaign_state,
            }
            initial_state = build_initial_state(
                profile_name,
                current_direction,
                next_run_seed,
                continue_loop=False,
            )
            continue

        if profile.get("director", {}).get("enabled"):
            from core.graph import director

            if can_start and not can_start(profile, completed_runs):
                decision = director.stop("Iteration or trial budget exhausted")
            else:
                decision = director.decide(profile, final_state)
            log.info("Scientific director | %s: %s", decision["action"], decision["reason"])
            write_snapshot(profile_name, "director", {**final_state, "director_decision": decision})
            from core.graph.history import record
            record(dev_path("state",profile_name),"director",{**final_state,"director_decision":decision},{"director_decision":decision})
            if decision["action"] == "stop":
                break
            start_node, carry = director.followup(final_state, decision)
            current_direction = decision["direction"]
            initial_state = build_initial_state(
                profile_name, current_direction,
                {**campaign_state, **carry, "root_run_family_id": root_run_family_id,
                 "root_research_direction": root_research_direction},
                continue_loop=True,
            )
            continue

        next_seed = next_loop_seed(profile_name, current_direction, final_state)
        if not next_seed:
            break
        next_direction = str(next_seed["research_direction"])
        if not next_direction or next_direction in seen_directions:
            log.info("Loop stopping because next direction is empty or already seen: %r", next_direction)
            break
        log.info(
            "Loop continuing with next_step=%r next_direction=%r",
            next_seed.get("source_next_step_title"),
            next_direction,
        )
        current_direction = next_direction
        next_run_seed = {
            "research_direction": current_direction,
            "root_run_family_id": root_run_family_id,
            "root_research_direction": root_research_direction,
            "source_next_step_record_id": next_seed["source_next_step_record_id"],
            "source_next_step_title": next_seed["source_next_step_title"],
            **campaign_state,
        }
        initial_state = build_initial_state(
            profile_name,
            current_direction,
            next_run_seed,
            continue_loop=True,
        )
