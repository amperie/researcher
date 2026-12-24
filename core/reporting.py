"""Terminal result rendering, separate from graph orchestration."""

def print_results(state: dict, profile_name: str) -> None:
    print("\n" + "=" * 72)
    outcome = state.get("pipeline_outcome") or {}
    status = outcome.get("status", "completed")
    print(f"PIPELINE {'COMPLETE' if status == 'completed' else status.upper()}  [{profile_name}]")
    if outcome.get("reason"):
        print(outcome["reason"])
    if state.get("scientific_state"):
        print(state["scientific_state"].get("summary_markdown", ""))
    print("=" * 72)

    stored = state.get("stored_result_ids") or []
    if stored:
        print(f"Stored results ({len(stored)}): {stored}")

    eval_summary = state.get("evaluation_summary") or {}
    if eval_summary:
        best = eval_summary.get("best_proposal")
        best_val = eval_summary.get("best_metric_value")
        metric = eval_summary.get("best_metric_name", "")
        if best:
            print(f"Best result: {best} — {metric}={best_val:.4f}" if isinstance(best_val, float) else f"Best: {best}")

    next_steps = state.get("next_steps") or []
    if next_steps:
        print(f"\nProposed next steps ({len(next_steps)}):")
        for i, s in enumerate(next_steps, 1):
            print(f"  {i}. [{s.get('priority', '?')}] {s.get('title', '(no title)')}")
            if s.get("rationale"):
                print(f"     {s['rationale']}")
            if s.get("suggested_direction"):
                print(f"     → {s['suggested_direction']}")
    selection = state.get("next_step_selection") or {}
    dropped = selection.get("dropped") or []
    if selection:
        print(
            f"\nNext-step selection: mode={selection.get('ranking_mode', '?')} "
            f"selected={len(selection.get('selected') or [])} dropped={len(dropped)}"
        )
        for item in dropped[:5]:
            title = item.get("title") or item.get("suggested_direction") or "(untitled)"
            print(f"  drop: {title} [{item.get('drop_reason', '?')}]")
        if len(dropped) > 5:
            print(f"  ... {len(dropped) - 5} more dropped candidate(s)")

    errors = state.get("errors") or []
    if errors:
        print(f"\nErrors ({len(errors)}):")
        for e in errors:
            print(f"  - {e}")

    print("=" * 72 + "\n")
