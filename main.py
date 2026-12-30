"""Research pipeline CLI."""
from __future__ import annotations

from researcher.titles import short_title
from researcher.storage import FileStore
import argparse
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from core.utils.stdio import configure_output as _configure_output
from configs.config import dev_path
from core.handoffs import resolve_next_step_seed, resolve_proposal_seed, resolve_run_handoff_seed
from core.graph.builder import pipeline_steps
from core.application import build_initial_state, run_pipeline_graph as _application_run
from core.reporting import print_results as _print_results
from core.graph import checkpoints
from core.maintenance.dev_cleanup import run_periodic_dev_cleanup
from core.pipeline_resume import build_resume_state, ensure_resume_state_for_node
from core.utils.logger import setup_logging, get_logger, temporarily_raise_console_log_level

log = get_logger(__name__)

_CLI_EPILOG = """Examples:
  python main.py --list-profiles
  python main.py --profile example --direction "Compare baselines"
  python main.py --mode brainstorm --direction "Explore a hypothesis"
  python brainstorm.py -h"""


class _BrainstormSpinner:
    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._message = ""
        self._stream = sys.stdout

    def start(self, message: str) -> None:
        self.stop()
        self._message = str(message or "").strip() or "thinking"
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="brainstorm-spinner", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        thread = self._thread
        if thread is None:
            return
        self._stop_event.set()
        thread.join(timeout=0.5)
        self._thread = None
        self._clear_line()

    def _run(self) -> None:
        frames = ["|", "/", "-", "\\"]
        index = 0
        while not self._stop_event.is_set():
            frame = frames[index % len(frames)]
            print(f"\r[{frame}] {self._message}...", end="", file=self._stream, flush=True)
            index += 1
            if self._stop_event.wait(0.1):
                break

    def _clear_line(self) -> None:
        print("\r" + (" " * 80) + "\r", end="", file=self._stream, flush=True)


_BRAINSTORM_ROLE_COLORS = {
    "facilitator": "\x1b[38;5;81m",
    "skeptic": "\x1b[38;5;179m",
    "researcher": "\x1b[38;5;114m",
    "seed": "\x1b[38;5;141m",
}
_ANSI_RESET = "\x1b[0m"
_ANSI_CHECKPOINT = "\x1b[1;38;5;82m"    # bold bright green
_ANSI_INTERRUPTED = "\x1b[1;38;5;214m"  # bold orange
_ANSI_MARKER = "\x1b[38;5;67m"          # steel blue — subtle section markers
_ANSI_LABEL = "\x1b[38;5;244m"          # medium gray — summary/plan labels

_BRAINSTORM_BANNERS: dict[str, tuple[str, str]] = {
    "[checkpoint]":      (_ANSI_CHECKPOINT, "CHECKPOINT"),
    "[interrupted]":     (_ANSI_INTERRUPTED, "INTERRUPTED"),
    "[current thinking]": (_ANSI_MARKER,    "Current thinking"),
    "[plan]":            (_ANSI_MARKER,      "Plan"),
}

_SUMMARY_LABELS = {
    "goal", "agreed", "ideas", "risks", "evidence", "questions", "next",
    "direction", "refined ideas", "proposals", "implementation plans",
    "constraints", "exclusions", "success criteria", "unresolved questions",
}


def _brainstorm_banner(label: str, color: str, width: int = 68) -> str:
    inner = f" {label} "
    pad = max(2, (width - len(inner)) // 2)
    right_pad = width - pad - len(inner)
    return f"{color}{'─' * pad}{inner}{'─' * right_pad}{_ANSI_RESET}"


def _write_state_snapshot(profile_name: str, step_name: str, state: dict[str, Any]) -> None:
    serialisable: dict[str, Any] = {}
    for key, value in state.items():
        try:
            json.dumps(value, default=str)
            serialisable[key] = value
        except Exception:
            log.debug("main | Skipping non-serialisable key %r", key)
    checkpoints.write(dev_path("state", profile_name), step_name, serialisable)


def _format_brainstorm_cli_output(text: str) -> str:
    raw = str(text or "")
    lines = raw.splitlines()
    if not lines:
        return raw
    formatted: list[str] = []
    for line in lines:
        formatted.append(_colorize_brainstorm_role_line(line))
    suffix = "\n" if raw.endswith("\n") else ""
    return "\n".join(formatted) + suffix


def _colorize_brainstorm_role_line(line: str) -> str:
    raw = str(line or "")
    key = raw.strip().lower()

    # Checkpoint / section banners
    if key in _BRAINSTORM_BANNERS:
        color, label = _BRAINSTORM_BANNERS[key]
        return _brainstorm_banner(label, color)

    # Role-name tags: [facilitator] ..., [skeptic] ..., etc.
    if raw.lstrip().startswith("["):
        stripped = raw.lstrip()
        closing = stripped.find("]")
        if closing > 1:
            role_name = stripped[1:closing].strip().lower()
            color = _BRAINSTORM_ROLE_COLORS.get(role_name)
            if color:
                leading = raw[: len(raw) - len(stripped)]
                prefix = stripped[: closing + 1]
                rest = stripped[closing + 1:]
                return f"{leading}{color}{prefix}{_ANSI_RESET}{rest}"

    # Summary / plan section labels: "Goal: text", "Agreed:", "Risks:", etc.
    colon = raw.find(":")
    if colon > 0:
        label_text = raw[:colon].strip().lower()
        if label_text in _SUMMARY_LABELS:
            return f"{_ANSI_LABEL}{raw[:colon + 1]}{_ANSI_RESET}{raw[colon + 1:]}"

    return raw


def _build_parser(*, brainstorm_only: bool = False) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Configuration-driven research pipeline and interactive brainstorm runner.",
        epilog=_CLI_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--profile", type=str, default=None,
                        help="Profile name from configs/profiles, e.g. example. If omitted, the CLI prompts when multiple profiles exist.")
    parser.add_argument(
        "--mode",
        type=str,
        default="pipeline",
        choices=["pipeline", "brainstorm"],
        help="Runner mode. pipeline executes the graph; brainstorm starts an interactive planning session.",
    )
    parser.add_argument("--direction", type=str, default=None,
                        help="Research question. Omit it to be prompted when starting a fresh session.")
    parser.add_argument(
        "--brainstorm-config",
        "--config",
        type=str,
        default=None,
        help="Brainstorm YAML config path. --config is the short alias.",
    )
    parser.add_argument(
        "--resume-brainstorm",
        type=str,
        default=None,
        help="Existing brainstorm session id to resume.",
    )
    parser.add_argument(
        "--source-experiment",
        type=str,
        default=None,
        help="Prior experiment_result id. Used with seeds in pipeline mode or imported as context in brainstorm mode.",
    )
    parser.add_argument(
        "--handoff",
        type=str,
        default=None,
        help="Saved run_handoff id. Pipeline launches from it; brainstorm imports it as editable context.",
    )
    parser.add_argument(
        "--proposal-seed",
        type=str,
        default=None,
        help="Saved proposal_seed id. Pipeline starts from proposed experiments; brainstorm imports it.",
    )
    parser.add_argument(
        "--next-step",
        type=str,
        default=None,
        help="Persisted next_step id. Pipeline runs the recommendation; brainstorm imports it.",
    )
    parser.add_argument(
        "--resume-from",
        type=str,
        default=None,
        help="Memory record id used to rebuild pipeline state for resume.",
    )
    parser.add_argument(
        "--resume-snapshot",
        nargs="?",
        const="auto",
        default=None,
        help=(
            "Load resume state from a JSON snapshot. With no value, loads "
            "dev/state/<profile>/after_<previous-node>.json for --start-node."
        ),
    )
    parser.add_argument(
        "--start-node",
        type=str,
        default=None,
        help="Pipeline node to start at, then continue through remaining profile steps.",
    )
    parser.add_argument(
        "--force-dataset-refresh",
        action="store_true",
        default=False,
        help="Regenerate datasets instead of reusing memory records or local CSVs.",
    )
    parser.add_argument("--campaign-id", type=str, default=None, help="Campaign id to attach to stored results.")
    parser.add_argument("--campaign-title", type=str, default=None, help="Human-readable campaign title.")
    parser.add_argument("--campaign-variant-id", type=str, default=None, help="Variant id within the campaign.")
    parser.add_argument("--campaign-variant-title", type=str, default=None, help="Human-readable variant title.")
    parser.add_argument("--campaign-variant-index", type=int, default=0, help="1-based variant index within the campaign.")
    parser.add_argument("--campaign-size", type=int, default=0, help="Total planned variants in the campaign.")
    parser.add_argument("--local-results-dir", help="Archive results locally instead of Mongo and vector memory writes")
    parser.add_argument("--skip-research", action="store_true", help="Disable director routing back to research")
    parser.add_argument("--loop", action="store_true", default=False,
                        help="After each pipeline run, continue with the top proposed next_step until no new step remains.")
    parser.add_argument(
        "--run-next-steps-once",
        action="store_true",
        default=False,
        help="Run the initial pipeline once, then run each proposed next_step once and stop.",
    )
    parser.add_argument("--list-profiles", action="store_true",
                        help="List available profiles and exit.")
    ops = parser.add_mutually_exclusive_group()
    ops.add_argument("--preflight", action="store_true", help="Check provider readiness without starting a trial.")
    ops.add_argument("--assets", choices=["push", "pull", "verify"], help="Sync pinned provider inputs via MinIO.")
    parser.add_argument("--list-nodes", action="store_true",
                        help="List pipeline nodes for the selected profile and exit.")
    if brainstorm_only:
        parser.description = "Start or resume an interactive Researcher brainstorm."
        parser.epilog = ('Examples:\n  python brainstorm.py --direction "Compare baselines"\n'
                         '  python brainstorm.py --profile example --resume-brainstorm SESSION_ID\n\n'
                         'At the brainstorm prompt, type help to list interactive commands.')
        visible = {"help", "profile", "direction", "brainstorm_config", "resume_brainstorm",
                   "source_experiment", "handoff", "proposal_seed", "next_step", "list_profiles"}
        for action in parser._actions:
            if action.dest not in visible:
                action.help = argparse.SUPPRESS
    return parser


def parse_args(argv: list[str] | None = None, *, brainstorm_only: bool = False) -> argparse.Namespace:
    parser = _build_parser(brainstorm_only=brainstorm_only)
    args_list = list(sys.argv[1:] if argv is None else argv)
    if len(args_list) == 1 and args_list[0].strip().lower() == "help":
        parser.print_help()
        raise SystemExit(0)
    args = parser.parse_args(args_list)
    if brainstorm_only:
        args.mode = "brainstorm"
    return args


def _choose_run_mode(args: argparse.Namespace) -> str:
    if args.loop:
        return "loop"
    if args.run_next_steps_once:
        return "next_steps_once"

    print("\nRun mode:")
    print("  1. Run once with the given direction")
    print("  2. Run once, then run all proposed next steps once")
    print("  3. Continuous loop using the top proposed next step")
    choice = input("Choose mode [1/2/3, default 1]: ").strip()
    if choice == "2":
        return "next_steps_once"
    if choice == "3":
        return "loop"
    return "single"



def run_pipeline_graph(
    profile_name: str,
    profile: dict[str, Any],
    *,
    initial_state: dict[str, Any],
    start_node: str,
    print_results: bool = True,
) -> dict[str, Any]:
    """Compatibility facade for callers of the historic CLI module."""
    return _application_run(profile_name, profile, initial_state=initial_state,
                            start_node=start_node, print_results=print_results,
                            write_snapshot=_write_state_snapshot, reporter=_print_results)


def main(*, brainstorm_only: bool = False) -> None:
    _configure_output()
    args = parse_args(brainstorm_only=brainstorm_only)
    if args.preflight or args.assets:
        from core.plugins.loader import load_adapter
        from core.utils.profile_loader import load_profile as lookup
        if not args.profile:
            raise SystemExit("Specify --profile for provider operations")
        raise SystemExit(load_adapter(lookup(args.profile)).operate(args.profile, args.assets))
    setup_logging()
    cleanup = run_periodic_dev_cleanup()
    if not cleanup.skipped and (cleanup.deleted_files or cleanup.deleted_dirs or cleanup.errors):
        log.info(
            "dev_cleanup | files=%d dirs=%d errors=%d",
            len(cleanup.deleted_files),
            len(cleanup.deleted_dirs),
            len(cleanup.errors),
        )
    if args.list_profiles:
        from core.utils.profile_loader import list_profiles
        profiles = list_profiles()
        if profiles:
            print("Available profiles:")
            for p in profiles:
                print(f"  {p}")
        else:
            print("No profiles found in configs/profiles/")
        return

    # Resolve profile
    profile_name = args.profile
    if not profile_name:
        from core.utils.profile_loader import list_profiles
        available = list_profiles()
        if not available:
            print("Error: no profiles found in configs/profiles/", file=sys.stderr)
            sys.exit(1)
        if len(available) == 1:
            profile_name = available[0]
            log.info("Auto-selected only available profile: %r", profile_name)
        else:
            print(f"Available profiles: {available}")
            profile_name = input("Profile: ").strip()

    from core.utils.profile_loader import load_profile
    try:
        profile = load_profile(profile_name)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error loading profile {profile_name!r}: {exc}", file=sys.stderr)
        sys.exit(1)
    if args.local_results_dir:
        profile.setdefault("storage", {})["local_results_dir"] = args.local_results_dir
        profile.setdefault("next_steps", {})["prior_run_similarity_threshold"] = None
    if args.skip_research:
        profile.setdefault("director", {})["skip_research"] = True
    if args.force_dataset_refresh:
        _force_dataset_refresh(profile)

    if args.mode == "brainstorm":
        _run_brainstorm_mode(args, profile_name, profile)
        return

    if args.list_nodes:
        print("Pipeline nodes:")
        for step in pipeline_steps(profile):
            print(f"  {step}")
        return


    if args.resume_from and args.resume_snapshot:
        print("Error: --resume-from and --resume-snapshot cannot be used together.", file=sys.stderr)
        sys.exit(1)

    if (args.resume_from or args.resume_snapshot) and (
        args.direction or args.source_experiment or args.handoff or args.proposal_seed or args.next_step
    ):
        print(
            "Error: resume options cannot be used together with --direction, --source-experiment, --handoff, --proposal-seed, or --next-step.",
            file=sys.stderr,
        )
        sys.exit(1)

    if args.direction and (args.source_experiment or args.handoff or args.proposal_seed or args.next_step):
        print("Error: --direction cannot be used together with --source-experiment, --handoff, --proposal-seed, or --next-step.", file=sys.stderr)
        sys.exit(1)

    start_node = _resolve_start_node(profile_name, profile, args)
    profile_steps = pipeline_steps(profile)
    if not (args.resume_from or args.resume_snapshot) and start_node != profile_steps[0]:
        print(
            f"Error: --start-node {start_node!r} requires --resume-from or --resume-snapshot because it is not the pipeline entry node.",
            file=sys.stderr,
        )
        sys.exit(1)

    # Resolve direction
    if args.resume_from:
        try:
            seed = build_resume_state(profile, str(args.resume_from or ""))
            ensure_resume_state_for_node(start_node, seed)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)
        log.info(
            "Resolved resume state profile=%r source_record=%r start_node=%r direction=%r",
            profile_name,
            args.resume_from,
            start_node,
            seed.get("research_direction"),
        )
    elif args.resume_snapshot:
        try:
            seed = _load_resume_snapshot(profile_name, profile, start_node, str(args.resume_snapshot or "auto"))
            ensure_resume_state_for_node(start_node, seed)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)
        log.info(
            "Resolved snapshot resume state profile=%r snapshot=%r start_node=%r direction=%r",
            profile_name,
            args.resume_snapshot,
            start_node,
            seed.get("research_direction"),
        )
    else:
        seed = _resolve_initial_seed(profile, profile_name, args)
    direction = str(seed["research_direction"])

    if args.loop and args.run_next_steps_once:
        print("Error: --loop and --run-next-steps-once cannot be used together.", file=sys.stderr)
        sys.exit(1)

    run_mode = _choose_run_mode(args)

    log.info("Starting pipeline — profile=%r, direction=%r mode=%s", profile_name, direction, run_mode)

    campaign_state = {
        "campaign_id": str(args.campaign_id or seed.get("campaign_id") or ""),
        "campaign_title": short_title(args.campaign_title or seed.get("campaign_title") or direction),
        "campaign_variant_id": str(args.campaign_variant_id or seed.get("campaign_variant_id") or ""),
        "campaign_variant_title": str(args.campaign_variant_title or seed.get("campaign_variant_title") or ""),
        "campaign_variant_index": int(args.campaign_variant_index or seed.get("campaign_variant_index") or 0),
        "campaign_size": int(args.campaign_size or seed.get("campaign_size") or 0),
    }
    from core.application import run_iterations
    run_iterations(profile_name, profile, seed=seed, start_node=start_node,
                   run_mode=run_mode, campaign_state=campaign_state,
                   run_graph=run_pipeline_graph, reporter=_print_results,
                   write_snapshot=_write_state_snapshot,
                   next_step_seeds=_next_step_seeds, next_loop_seed=_next_loop_seed)



def _resolve_start_node(profile_name: str, profile: dict[str, Any], args: argparse.Namespace) -> str:
    steps = pipeline_steps(profile)
    if args.start_node:
        if args.start_node not in steps:
            print(
                f"Error: start node {args.start_node!r} is not in pipeline: {steps}",
                file=sys.stderr,
            )
            sys.exit(1)
        return str(args.start_node)

    if args.resume_from or args.resume_snapshot:
        print("\nStart node options:")
        for index, step in enumerate(steps, 1):
            print(f"  {index}. {step}")
        choice = input(f"[{profile_name}] Start at node [default {steps[0]}]: ").strip()
        if not choice:
            return steps[0]
        if choice.isdigit():
            selected = int(choice)
            if 1 <= selected <= len(steps):
                return steps[selected - 1]
        if choice in steps:
            return choice
        print(f"Error: invalid start node selection {choice!r}.", file=sys.stderr)
        sys.exit(1)

    return steps[0]


def _load_resume_snapshot(
    profile_name: str,
    profile: dict[str, Any],
    start_node: str,
    snapshot: str,
) -> dict[str, Any]:
    path = _resume_snapshot_path(profile_name, profile, start_node, snapshot)
    if not path.exists():
        raise ValueError(f"Resume snapshot not found: {path}")
    try:
        state = FileStore.load(path)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Resume snapshot is not valid JSON: {path}: {exc}") from exc
    if not isinstance(state, dict):
        raise ValueError(f"Resume snapshot must contain a JSON object: {path}")
    expected_stage = None
    if snapshot == "auto":
        steps = pipeline_steps(profile)
        expected_stage = _canonical_step_name(steps[steps.index(start_node) - 1])
    checkpoints.verify(state, profile_name, path, expected_stage)
    if state.get("checkpoint_schema") == 1:
        state["resume_completed_stages"] = list(state.get("completed_stages") or [])
    else:
        state.pop("resume_completed_stages", None)
    state.setdefault("profile_name", profile_name)
    state.setdefault("errors", [])
    return state


def _resume_snapshot_path(profile_name: str, profile: dict[str, Any], start_node: str, snapshot: str) -> Path:
    if snapshot and snapshot != "auto":
        return Path(snapshot).expanduser().resolve()
    steps = pipeline_steps(profile)
    if start_node not in steps:
        raise ValueError(f"Start node {start_node!r} is not in pipeline: {steps}")
    index = steps.index(start_node)
    if index <= 0:
        raise ValueError("--resume-snapshot auto requires --start-node to be after the first pipeline node")
    previous = _canonical_step_name(steps[index - 1])
    return checkpoints.resolve(dev_path("state", profile_name), previous)


def _canonical_step_name(node_name: str) -> str:
    raw = str(node_name or "").strip().lower()
    return raw.replace(" ", "_").replace("-", "_") if raw else "unknown"


def _force_dataset_refresh(profile: dict[str, Any]) -> None:
    for dataset in profile.get("datasets") or []:
        if isinstance(dataset, dict):
            dataset["overwrite_existing_dataset"] = True


def _resolve_initial_seed(profile: dict[str, Any], profile_name: str, args: argparse.Namespace) -> dict[str, Any]:
    selected_seed_args = [
        bool(args.handoff),
        bool(args.proposal_seed),
        bool(args.next_step),
    ]
    if sum(1 for item in selected_seed_args if item) > 1:
        print("Error: --handoff, --proposal-seed, and --next-step cannot be used together.", file=sys.stderr)
        sys.exit(1)

    if args.next_step:
        try:
            seed = resolve_next_step_seed(
                profile,
                next_step_record_id=str(args.next_step or ""),
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)
        log.info(
            "Resolved next step seed profile=%r next_step=%r direction=%r",
            profile_name,
            args.next_step,
            seed.get("research_direction"),
        )
        return seed

    if args.proposal_seed:
        try:
            seed = resolve_proposal_seed(
                profile,
                source_experiment_record_id=str(args.source_experiment or ""),
                proposal_seed_record_id=str(args.proposal_seed or ""),
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)
        log.info(
            "Resolved proposal seed profile=%r source_experiment=%r proposal_seed=%r",
            profile_name,
            args.source_experiment,
            args.proposal_seed,
        )
        return seed

    if args.handoff or args.source_experiment:
        try:
            seed = resolve_run_handoff_seed(
                profile,
                source_experiment_record_id=str(args.source_experiment or ""),
                handoff_record_id=str(args.handoff or ""),
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)
        log.info(
            "Resolved saved handoff seed profile=%r source_experiment=%r handoff=%r direction=%r",
            profile_name,
            args.source_experiment,
            args.handoff,
            seed.get("research_direction"),
        )
        return seed

    direction = str(args.direction or "").strip()
    if not direction:
        direction = input(f"[{profile_name}] Research direction: ").strip()
    if not direction:
        print("Error: a research direction is required.", file=sys.stderr)
        sys.exit(1)
    return {"research_direction": direction}


def _next_loop_seed(profile_name: str, current_direction: str, state: dict[str, Any]) -> dict[str, str] | None:
    seeds = _next_step_seeds(profile_name, current_direction, state)
    return seeds[0] if seeds else None


def _next_step_seeds(profile_name: str, current_direction: str, state: dict[str, Any]) -> list[dict[str, str]]:
    from core.application import next_step_seeds
    return next_step_seeds(profile_name,current_direction,state)


def _edit_brainstorm_plan(state: dict[str, Any], brainstorm_cfg: dict[str, Any]) -> dict[str, Any]:
    import os
    import shlex
    import subprocess
    import tempfile
    from pathlib import Path as _Path
    from core.brainstorm.handoff import build_execution_handoff
    from core.brainstorm.summaries import render_consensus_summary

    plan = dict(state.get("plan_draft") or {})
    plan_text = json.dumps(plan, indent=2, ensure_ascii=False)

    editor = (
        os.environ.get("EDITOR")
        or os.environ.get("VISUAL")
        or ("notepad" if sys.platform == "win32" else "vi")
    )

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", prefix="brainstorm_plan_",
        delete=False, encoding="utf-8",
    ) as tmp:
        tmp.write(plan_text)
        tmp_path = tmp.name

    print(f"Opening plan in {editor!r} — save and close to apply changes.")
    try:
        subprocess.run(shlex.split(editor) + [tmp_path], check=False)
        edited_text = FileStore.text(_Path(tmp_path), encoding="utf-8")
    except Exception as exc:
        print(f"Editor error: {exc}", file=sys.stderr)
        return state
    finally:
        try:
            _Path(tmp_path).unlink()
        except OSError:
            pass

    if edited_text.strip() == plan_text.strip():
        print("No changes.")
        return state

    try:
        edited = json.loads(edited_text)
    except json.JSONDecodeError as exc:
        print(f"Invalid JSON — changes discarded: {exc}", file=sys.stderr)
        return state

    if not isinstance(edited, dict):
        print("Plan must be a JSON object — changes discarded.", file=sys.stderr)
        return state

    state["approved_plan"] = False
    state["plan_draft"] = edited
    state["execution_handoff"] = build_execution_handoff(state, brainstorm_cfg)
    state["last_summary"] = render_consensus_summary(state)
    print("Plan updated.")
    return state


def _run_brainstorm_mode(args: argparse.Namespace, profile_name: str, profile: dict[str, Any]) -> None:
    from core.brainstorm import (
        BrainstormEngine,
        HELP_TEXT,
        BrainstormConfigError,
        create_brainstorm_state,
        execute_brainstorm_handoff,
        list_brainstorm_configs,
        load_brainstorm_config,
        load_brainstorm_session,
        persist_brainstorm_session,
        resolve_brainstorm_seed,
    )

    brainstorm_cfg = _load_brainstorm_config_for_cli(
        profile_name=profile_name,
        path=args.brainstorm_config,
        load_brainstorm_config_fn=load_brainstorm_config,
        list_brainstorm_configs_fn=list_brainstorm_configs,
        error_type=BrainstormConfigError,
    )
    engine = BrainstormEngine(profile, brainstorm_cfg)

    if args.resume_brainstorm:
        state = load_brainstorm_session(profile, str(args.resume_brainstorm))
    else:
        try:
            seed = resolve_brainstorm_seed(
                profile,
                source_experiment_record_id=str(args.source_experiment or ""),
                handoff_record_id=str(args.handoff or ""),
                proposal_seed_record_id=str(args.proposal_seed or ""),
                next_step_record_id=str(args.next_step or ""),
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)
        direction = str(seed.get("research_direction") or args.direction or "").strip()
        if not direction:
            direction = input(f"[{profile_name}] Brainstorm direction: ").strip()
        if not direction:
            print("Error: a brainstorm direction is required.", file=sys.stderr)
            sys.exit(1)
        state = create_brainstorm_state(
            profile_name=profile_name,
            direction=direction,
            brainstorm_cfg=brainstorm_cfg,
            seed=seed,
        )

    def _emit(text: str) -> None:
        if text:
            print(_format_brainstorm_cli_output(text).rstrip())

    spinner = _BrainstormSpinner()

    def _on_role_start(role: dict[str, Any], _round_index: int) -> None:
        role_name = str(role.get("name") or role.get("persona_type") or "role").strip()
        spinner.start(f"{role_name} thinking")

    def _on_role_end(_role: dict[str, Any], _round_index: int) -> None:
        spinner.stop()

    try:
        with temporarily_raise_console_log_level("WARNING"):
            state = engine.run_until_pause(
                state,
                emit=_emit,
                on_role_start=_on_role_start,
                on_role_end=_on_role_end,
            )
        persist_brainstorm_session(profile, brainstorm_cfg, state)

        while True:
            if state.get("status") == "cancelled":
                print("Brainstorm session exited.")
                return
            if state.get("status") == "approved_for_execution":
                start_node, result = execute_brainstorm_handoff(
                    state,
                    brainstorm_cfg,
                    build_initial_state_fn=build_initial_state,
                    run_pipeline_graph_fn=run_pipeline_graph,
                    profile_name=profile_name,
                    profile=profile,
                )
                persist_brainstorm_session(profile, brainstorm_cfg, state)
                for run in result.get("runs", []):
                    print(f"{run['candidate']} [{run['status']}] {run['_id']}")
                    for error in run.get("errors", []):
                        print(f"  {error}")
                print(f"Brainstorm handoff executed from node: {start_node}")
                return

            command = input("brainstorm> ").strip()
            if not command:
                command = "continue"
            if command == "help":
                print(HELP_TEXT.rstrip())
                continue
            if command == "edit_plan":
                state = _edit_brainstorm_plan(state, brainstorm_cfg)
                persist_brainstorm_session(profile, brainstorm_cfg, state)
                continue
            if command == "execute":
                state = engine.apply_command(
                    state,
                    command,
                    emit=_emit,
                    on_role_start=_on_role_start,
                    on_role_end=_on_role_end,
                )
            else:
                with temporarily_raise_console_log_level("WARNING"):
                    state = engine.apply_command(
                        state,
                        command,
                        emit=_emit,
                        on_role_start=_on_role_start,
                        on_role_end=_on_role_end,
                    )
            persist_brainstorm_session(profile, brainstorm_cfg, state)
    finally:
        spinner.stop()


def _load_brainstorm_config_for_cli(
    *,
    profile_name: str,
    path: str | None,
    load_brainstorm_config_fn,
    list_brainstorm_configs_fn,
    error_type,
) -> dict[str, Any]:
    if not path:
        config_paths = list_brainstorm_configs_fn()
        if config_paths:
            selected = _select_brainstorm_config_path(profile_name=profile_name, config_paths=config_paths)
            return load_brainstorm_config_fn(str(selected))
    try:
        return load_brainstorm_config_fn(path)
    except error_type as exc:
        if path:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)
        config_paths = list_brainstorm_configs_fn()
        if not config_paths:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)
        selected = _select_brainstorm_config_path(profile_name=profile_name, config_paths=config_paths)
        return load_brainstorm_config_fn(str(selected))


def _select_brainstorm_config_path(*, profile_name: str, config_paths: list[Any]) -> Any:
    normalized_paths = [str(item) for item in config_paths]
    if len(normalized_paths) == 1:
        print(f"[{profile_name}] Brainstorm config: {normalized_paths[0]}")
        return config_paths[0]
    default_index = _default_brainstorm_config_index(profile_name=profile_name, config_paths=normalized_paths)
    print(f"\n[{profile_name}] Brainstorm config:")
    for index, config_path in enumerate(normalized_paths, 1):
        marker = " (default)" if index == default_index else ""
        print(f"  {index}. {config_path.rsplit('/', 1)[-1].rsplit(chr(92), 1)[-1]}{marker}")
    choice = input(f"Choose brainstorm config [default {default_index}]: ").strip()
    selected_index = default_index
    if choice:
        if not choice.isdigit():
            print(f"Error: invalid brainstorm config selection {choice!r}.", file=sys.stderr)
            sys.exit(1)
        selected_index = int(choice)
    if not (1 <= selected_index <= len(normalized_paths)):
        print(f"Error: invalid brainstorm config selection {selected_index!r}.", file=sys.stderr)
        sys.exit(1)
    return config_paths[selected_index - 1]


def _default_brainstorm_config_index(*, profile_name: str, config_paths: list[str]) -> int:
    profile_token = str(profile_name or "").strip().lower()
    if profile_token:
        for index, path in enumerate(config_paths, 1):
            filename = path.rsplit("/", 1)[-1].rsplit(chr(92), 1)[-1].lower()
            if profile_token in filename.split("."):
                return index
    return 1


if __name__ == "__main__":
    main()
