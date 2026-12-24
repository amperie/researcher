# Phase 4 — Orchestration checkpoint (partial gate)

Starting commit: `039873e`. Baseline: `a009cdc`.

## Delivered
- Application initialization, graph invocation, terminal callbacks, top-level continuation/director handling and reporting have been moved out of entry-point-owned code. CLI compatibility wrappers retain existing signatures; graph campaign and web service point to the application service. Architecture test disallows core importing CLI/web entry points.
- Profile-scoped custom stage registration, versioned declaration schema, method preflight, unique stage IDs, declared input reads, linear prerequisites and successful-completion ledger, typed output names, namespace ownership, verified run-start checkpoint, stable origin and fenced result journal across resumes. No arbitrary conditional edges or automatic retry of uncertain custom effects. Existing built-in stage IDs, order, routing and supervisor callbacks remain. Scientific custom stages require explicit supervisor opt-in.
- Shared normalized job observation states used by graph polling and queue SDK, with raw v1 state/status dictionaries unchanged. Old detached graph process and Ray submission/check APIs remain; no unsafe assumption that an unknown observation permits retry.
- Corrected archive join of unambiguously attributable legacy records, now keeps ambiguous or historical records separate. Partial trial rows remain visible. Hypothesis classification with no finite criteria now remains unverified.
- Added SDK, provider, architecture and compatibility documentation and focused tests. No new mandatory SDK dependencies.
- UI redesign explicitly skipped. One-line Explorer status consistency correction to show a dependency-blocked job as blocked in its detail header; no layout, navigation, component or CSS refactor.

## Independent bug sweeps

A (static): examined entry points, plugin ownership, stages, preflight, graph/supervisor lifecycle, persistence and cumulative changes; found stale resume metadata, preflight side effects, reserved IDs, typed config gaps, extension evidence contamination, archive join ambiguity, partial trial projection and KG threshold defaults. Added contract regressions and corrected findings. Direct internal graph invocation remains a trusted caller interface; CLI resume validates checkpoint checksum, profile, state ledger, and lineage. A legacy in-process provider is not sandboxed.

B (runtime): independent subprocess stage registration and chaining with a local/remote profile manifest, declared inputs, CLI and HTTP read, supervisor opt-in/override prevention and error paths; actual local CPU batch and existing dependency-free SDK. Found duplicate effect on second resume and missing recoverable seed when first-stage snapshot write fails. New run-origin and entry checkpoint fixed both. Independent multistage retest across original and two resumed runs observed exactly one effect per stage; injected checkpoint write failure recovered the committed result without repeating effect. Representative real Chromium Explorer smoke and expanded desktop/mobile audit with actual disposable offline journal and queue; blocked header mismatch corrected and both scripts rerun successfully.

## Compatibility and limits

| Surface | Status |
|---|---|
| Existing v1 SDK/wire/CLI routes and legacy fixtures | Local tests passed |
| Local/offline provider and CPU execution | Exercised |
| Custom graph provider | Real subprocess, preflight/failure and resume tests passed |
| Legacy Ray/SSH integration | Existing mocked/contract tests only; no live worker available |
| Existing Explorer | Actual browser smoke/representative UX audit passed; no redesign |
| Installed/private provider repos, live MongoDB/Chroma/Neo4j/MinIO/MLflow, authorized remote GPU jobs | NOT VERIFIED (not available) |
| Private CI boundary check | NOT VERIFIED: required `PRIVATE_IDENTIFIER_HASHES` and approved policy not available; CI unchanged |

Rollback: revert phase locally; preserve phase 2 journal upgrade precautions and back up data. New custom-stage profiles must be removed/restored before using old graph code. No live database edits or migration, no new defaults for authentication or binding.

## Gate verdict

**PARTIAL — do not progress to the storage phase on this checkpoint.** Full common runtime-control parity (claim/run, cancel, report and recover adapters for legacy graph jobs, not only normalized observation) and complete durable identity for detached process/Ray jobs remain unfinished. V1 queue control is retained. Deliberate conditional/retry stage registration is not exposed; only supported bounded built-in routes and manifest timeouts are available. Full production compatibility and final release certification are not claimed. Do not weaken existing behavior or fake an unsupported cancellation. Finish and independently test the remaining control boundary before proceeding with phase 5. No remote push, merge or deployment.

## Revalidation
- Python 3.12.16; Node 24.24.0.
- `.venv/bin/python -m coverage run -m pytest -q tests navigator`: **385 passed in 34.24 s** (baseline 317).
- `coverage combine` and `coverage report --skip-covered`: **83.20%** combined branch/statement coverage (baseline 81.82%; +1.38 percentage points; prior phase 82.65%; +0.55).
- `python -S -m unittest discover -s tests -p test_sdk.py`: 5 passed.
- `python -S -m researcher examples/mae.json --db TEMP.db`: three held-out trial wins; disposable DB.
- Wheel built with normal isolated build; installed with `--no-deps` in fresh Python virtual environment; installed stage schema introspection and actual offline campaign passed. Attempted no-build-isolation/no-index builds could not find setuptools in the test venv; isolated build succeeded with its declared build dependency.
- `run_campaign.py --help`, all three original Node syntax checks and `git diff --check`: passed.
- `python -I -S tools/check_boundary.py`: exits with Missing PRIVATE_IDENTIFIER_HASHES, not verified. No policy bypass or changes.
- Real Chromium smoke and independent desktop/mobile audit: passed the representative fixture flows described in [validation checkpoint](validation-checkpoint.md). Retained keyboard-focus loss is a deferred UX finding, not a full accessibility certification.
