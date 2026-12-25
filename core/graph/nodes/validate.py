"""Validate generated implementations.

Validation is contract-first. Profiles can configure deterministic contract
tests with ``validate.contract_test``. LLM-generated tests are optional and only
used when ``validate.llm_generate_tests`` is true.

If tests fail, the existing LLM fix loop can still repair the generated
implementation up to ``validate.max_fix_retries``.
"""
from __future__ import annotations

from researcher.storage import FileStore
import ast
import json
from core.utils.stdio import command_parts, worker_env
import subprocess
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage

from configs.config import get_config, resolve_dev_path
from core.graph.nodes.artifact_refs import (
    register_implementation_artifact,
    register_validation_result_artifact,
    register_validation_test_artifact,
)
from core.graph.nodes.memory import persist_memory_records_for_state
from core.graph.nodes.code_safety import extract_python_source, validate_python_source
from core.graph.state import ResearchState
from core.llm.factory import get_llm
from core.plugins.execution import run_task
from core.plugins.loader import adapter_has, load_adapter
from core.utils.logger import get_logger
from core.utils.profile_loader import get_prompt

log = get_logger(__name__)


def validate_node(state: ResearchState, profile: dict) -> dict:
    implementations = state.get("implementations") or []
    if not implementations:
        log.warning("validate_node | No implementations to validate")
        return {"validation_results": []}

    validate_cfg = profile.get("validate") or {}
    auto_run: bool = validate_cfg.get("auto_run", True)
    contract_test: str | None = validate_cfg.get("contract_test")
    llm_generate_tests: bool = validate_cfg.get("llm_generate_tests", not bool(contract_test))
    max_retries: int = validate_cfg.get("max_fix_retries", 3)
    test_runner: str = validate_cfg.get("test_runner", "uv run pytest")
    test_output_dir = resolve_dev_path(
        validate_cfg.get("test_output_dir", "dev/experiments/tests")
    )
    test_output_dir.mkdir(parents=True, exist_ok=True)

    cfg = get_config()
    scan_context = _scan_context(profile)
    adapter = load_adapter(profile) if profile.get("experiment_adapter") else None

    updated_impls = list(implementations)
    validation_results: list[dict] = []
    errors = list(state.get("errors") or [])

    for idx, impl in enumerate(implementations):
        script_path = impl.get("script_path", "")
        class_name = impl.get("class_name", "unknown")
        proposal_name = impl.get("proposal_name") or class_name

        if not script_path or not Path(script_path).exists():
            log.warning("validate_node | Skipping %r - no valid script_path", class_name)
            validation_results.append({
                "script_path": script_path,
                "class_name": class_name,
                "proposal_name": proposal_name,
                "passed": False,
                "test_file": "",
                "test_output": "No script to validate",
                "attempts": 0,
                "test_source": "none",
            })
            continue

        code = FileStore.text(Path(script_path), encoding="utf-8")
        test_file = test_output_dir / f"test_{class_name}.py"

        try:
            test_code, test_source = _build_test_code(
                profile=profile,
                contract_test=contract_test,
                llm_generate_tests=llm_generate_tests,
                script_path=script_path,
                class_name=class_name,
                expected_feature_set_name=impl.get("proposal_name") or class_name,
                scan_context=scan_context,
                code=code,
            )
            FileStore.write(test_file, test_code, encoding="utf-8")
            log.info("validate_node | %s test file written - %s", test_source, test_file)
        except Exception as exc:
            log.error("validate_node | Test creation failed for %r: %s", class_name, exc)
            validation_results.append({
                "script_path": script_path,
                "class_name": class_name,
                "proposal_name": proposal_name,
                "passed": False,
                "test_file": str(test_file),
                "test_output": f"Test generation failed: {exc}",
                "attempts": 0,
                "test_source": "failed",
            })
            errors.append(f"validate: test generation failed for {class_name}: {exc}")
            continue

        if not auto_run:
            log.info("validate_node | auto_run=False - tests written, not executed")
            validation_results.append({
                "script_path": script_path,
                "class_name": class_name,
                "proposal_name": proposal_name,
                "passed": None,
                "test_file": str(test_file),
                "test_output": "auto_run=False",
                "attempts": 0,
                "test_source": test_source,
            })
            continue

        test_file_record = register_validation_test_artifact(
            profile,
            proposal_name=proposal_name,
            class_name=class_name,
            test_file=str(test_file),
            test_source=test_source,
            errors=errors,
        )
        passed = False
        test_output = ""
        attempts = 0
        current_code = code

        while attempts <= max_retries:
            preflight_error = _preflight_validation_error(current_code)
            if preflight_error:
                test_output = f"PREFLIGHT VALIDATION ERROR: {preflight_error}"
            else:
                runtime_spec = _validation_runtime_spec(adapter, profile)
                test_output = _run_tests(
                    test_runner,
                    str(test_file.resolve()),
                    cfg.validate_timeout_seconds,
                    profile=profile,
                    runtime_spec=runtime_spec,
                    script_source=current_code,
                    test_source=test_code,
                    script_name=Path(script_path).name,
                    test_name=test_file.name,
                    job_lineage=f"{state.get('checkpoint_origin_run_id') or state.get('checkpoint_run_id') or 'legacy'}:{attempts}",
                )
            passed = _pytest_output_passed(test_output)
            failure_summary = _summarize_test_failure(test_output)

            log.info(
                "validate_node | %r attempt %d/%d - passed=%s%s",
                class_name,
                attempts + 1,
                max_retries + 1,
                passed,
                f" - {failure_summary}" if failure_summary and not passed else "",
            )

            if passed or attempts == max_retries:
                break

            log.info(
                "validate_node | Requesting LLM fix for %r (attempt %d) - failure=%s",
                class_name,
                attempts + 1,
                failure_summary or "(no pytest failure summary parsed)",
            )
            try:
                fix_prompt = get_prompt(profile, "validate", "fix_system")
                llm = get_llm("validate", profile)
                fix_resp = llm.invoke([
                    SystemMessage(content=fix_prompt),
                    HumanMessage(
                        content=(
                            "Your response must be raw ASCII Python source only.\n"
                            "Do not include explanation, markdown fences, bullets, Unicode dashes, or any text before/after the code.\n\n"
                            f"Implementation:\n```python\n{current_code}\n```\n\n"
                            f"Test file:\n```python\n{test_code}\n```\n\n"
                            f"Failure output:\n{test_output[-3000:]}"
                        )
                    ),
                ])
                fixed_code = extract_python_source(fix_resp.content)
                validate_python_source(fixed_code, expected_class_name=class_name)
                FileStore.write(Path(script_path), fixed_code, encoding="utf-8")
                current_code = fixed_code
                log.info("validate_node | Fixed code written - %s", script_path)
            except Exception as exc:
                log.error("validate_node | Fix generation failed or was rejected: %s", exc)
                test_output = f"{test_output}\n\nFix response rejected: {exc}"
                break

            attempts += 1

        validation_result = {
            "script_path": script_path,
            "class_name": class_name,
            "proposal_name": proposal_name,
            "passed": passed,
            "test_file": str(test_file),
            "test_output": test_output[-2000:],
            "attempts": attempts,
            "test_source": test_source,
        }
        if test_file_record:
            validation_result["test_file_artifact_id"] = test_file_record["artifact_id"]
            validation_result["test_file_artifact_uri"] = test_file_record["uri"]

        updated_impls[idx] = {
            **impl,
            "script_path": script_path,
            "proposal_name": proposal_name,
            "validated": passed,
        }
        register_implementation_artifact(profile, updated_impls[idx], errors)
        if updated_impls[idx].get("stored_artifact_id"):
            validation_result["implementation_artifact_id"] = updated_impls[idx]["stored_artifact_id"]
            validation_result["implementation_artifact_uri"] = updated_impls[idx].get("stored_artifact_uri", "")

        result_record = register_validation_result_artifact(profile, validation_result, errors)
        if result_record:
            validation_result["stored_artifact_id"] = result_record["artifact_id"]
            validation_result["stored_artifact_uri"] = result_record["uri"]
        validation_results.append(validation_result)

        if not passed:
            errors.append(f"validate: {class_name} failed after {attempts} fix attempt(s)")
            log.warning(
                "validate_node | %r did not pass after %d attempts - %s",
                class_name,
                attempts,
                _summarize_test_failure(test_output) or "see validation_results.test_output",
            )

    delta = {
        "implementations": updated_impls,
        "validation_results": validation_results,
        "errors": errors,
    }
    try:
        persist_memory_records_for_state(profile, {**state, **delta})
    except Exception as exc:
        log.warning("validate_node | Memory persistence failed: %s", exc)
        delta["errors"] = errors + [f"validate: memory persistence failed: {exc}"]
    return delta


def _build_test_code(
    profile: dict,
    contract_test: str | None,
    llm_generate_tests: bool,
    script_path: str,
    class_name: str,
    expected_feature_set_name: str,
    scan_context: str,
    code: str,
) -> tuple[str, str]:
    if contract_test:
        return (
            _build_contract_test(
                profile=profile,
                contract_test=contract_test,
                script_path=script_path,
                class_name=class_name,
                expected_feature_set_name=expected_feature_set_name,
            ),
            f"contract:{contract_test}",
        )

    if llm_generate_tests:
        system_prompt = get_prompt(profile, "validate")
        llm = get_llm("validate", profile)
        resp = llm.invoke([
            SystemMessage(content=system_prompt),
            HumanMessage(content=f"Scan field context:\n{scan_context}\n\nCode to test:\n```python\n{code}\n```"),
        ])
        test_source = extract_python_source(resp.content)
        validate_python_source(test_source)
        return test_source, "llm_generated"

    raise ValueError("No validation contract configured and llm_generate_tests=False")


def _scan_context(profile: dict) -> str:
    datasets = profile.get("datasets") or []
    parts = []
    for ds in datasets:
        asf = ds.get("available_scan_fields") or {}
        parts.append(f"Dataset '{ds['name']}' guaranteed fields: {asf.get('guaranteed', [])}")
    return "\n".join(parts)


def _run_tests(
    test_runner: str,
    test_file: str,
    timeout: int,
    *,
    profile: dict | None = None,
    runtime_spec: dict | None = None,
    script_source: str | None = None,
    test_source: str | None = None,
    script_name: str | None = None,
    test_name: str | None = None,
    job_lineage: str | None = None,
) -> str:
    """Run tests and return combined stdout+stderr output."""
    runner = command_parts(test_runner)
    if runtime_spec and runner[:3] == ["python", "-m", "pytest"]:
        runner = command_parts(runtime_spec["python"]) + runner[1:]
    cmd = runner + [test_file, "-v", "--tb=short"]
    log.debug("validate_node | Running: %s", cmd)
    if runtime_spec:
        job_key = Path(test_file).stem
        if job_lineage:
            import hashlib
            import json

            payload_identity = json.dumps(
                [job_lineage, script_source, test_source, runtime_spec], sort_keys=True, default=str,
            )
            job_key += "_" + hashlib.sha256(payload_identity.encode()).hexdigest()[:20]
        try:
            result = run_task(
                {
                    "task_path": "core.plugins.framework_tasks.run_tests",
                    "payload": {
                        "cmd": cmd,
                        "cmd_prefix": runner,
                        "cmd_suffix": ["-v", "--tb=short"],
                        "test_path": test_name or Path(test_file).name,
                        "staged_files": {
                            (script_name or "generated_impl.py"): script_source or "",
                            (test_name or Path(test_file).name): test_source or "",
                        },
                        "env": {
                            "GENERATED_SCRIPT_PATH": script_name or "generated_impl.py",
                            "VALIDATION_PLATFORM_ROOT": "",
                        },
                        "timeout": timeout,
                        "cwd": runtime_spec.get("cwd"),
                    },
                    "python": str(runtime_spec["python"]),
                    "timeout": timeout + 5,
                    "plugin_name": str(runtime_spec.get("plugin_name") or "framework"),
                    "logger_prefixes": list(runtime_spec.get("logger_prefixes") or []),
                    "cwd": runtime_spec.get("cwd"),
                    "pythonpath_entries": list(runtime_spec.get("pythonpath_entries") or []),
                    "env": dict(runtime_spec.get("env") or {}),
                    "job_id": f"validate_{job_key}",
                    "job_dir": str(resolve_dev_path(f"dev/experiments/validation/jobs/{job_key}")),
                },
                profile or {},
                "validate",
                default_runner="sync",
            )
            return str(result.get("output") or "")
        except Exception as exc:
            return f"ERROR running tests: {exc}"
    # Generated tests outside the checkout must not collect sibling Temp directories.
    test_path = Path(test_file).resolve()
    if (not test_path.is_relative_to(Path.cwd()) and any(Path(arg).stem == "pytest" for arg in cmd)
            and not any(arg == "--rootdir" or arg.startswith("--rootdir=") for arg in cmd)):
        cmd.append("--rootdir=" + str(test_path.parent))
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            env=worker_env(),
            text=True, encoding="utf-8", errors="replace",
            timeout=timeout,
        )
        output = result.stdout + result.stderr
        log.debug("validate_node | Test exit code: %d", result.returncode)
        return output if result.returncode == 0 else f"FAILED (exit {result.returncode})\n{output}"
    except subprocess.TimeoutExpired:
        return f"TIMEOUT: tests exceeded {timeout}s"
    except Exception as exc:
        return f"ERROR running tests: {exc}"


def _validation_runtime_spec(adapter, profile: dict) -> dict | None:
    if adapter is None or not adapter_has(adapter, "external_runtime_spec"):
        return None
    try:
        spec = adapter.external_runtime_spec(profile, "validate")
    except Exception as exc:
        log.warning("validate_node | Failed to resolve external validation runtime: %s", exc)
        return None
    return spec if isinstance(spec, dict) and spec.get("python") else None


def _pytest_output_passed(output: str) -> bool:
    lowered = output.lower()
    return " passed" in lowered and "failed" not in lowered and "error" not in lowered


def _summarize_test_failure(output: str, max_chars: int = 700) -> str:
    """Extract a concise pytest failure/error summary for logs."""
    if not output:
        return ""

    lines = [line.rstrip() for line in output.splitlines()]
    selected: list[str] = []

    capture = False
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        lower = stripped.lower()

        if (
            stripped.startswith(("FAILED ", "ERROR "))
            or lower.startswith(("e       ", "e   ", "assert "))
            or "AssertionError" in stripped
            or "Traceback " in stripped
            or "short test summary info" in lower
        ):
            selected.append(stripped)
            capture = True
            continue

        if capture and (
            "::" in stripped
            or stripped.startswith(("E ", "E\t", "> "))
            or lower.startswith(("failed ", "error "))
        ):
            selected.append(stripped)

        if len(" | ".join(selected)) >= max_chars:
            break

    if not selected:
        tail = [line.strip() for line in lines[-12:] if line.strip()]
        selected = tail

    summary = " | ".join(selected)
    if len(summary) > max_chars:
        summary = summary[: max_chars - 3] + "..."
    return summary


def _strip_fences(text: str) -> str:
    return extract_python_source(text)


def _build_contract_test(
    profile: dict,
    contract_test: str,
    script_path: str,
    class_name: str,
    expected_feature_set_name: str,
) -> str:
    return load_adapter(profile).contract_test(contract_test, script_path, class_name, expected_feature_set_name)


def _preflight_validation_error(code: str) -> str:
    try:
        ast.parse(code)
    except SyntaxError as error:
        return str(error)
    return ""
