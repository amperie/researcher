# Phase 9 — Final validation and release decision

## Scope and decision

The compatibility-first implementation is integrated on the local
`refactor/compatibility-staged` branch, based on `a009cdc`. It is ready for
owner review and deployment-environment smoke testing, not certified for
production deployment. Phase 7 UI componentization and custom widget
registration remain deferred at the owner's request. The existing UI was
audited and narrowly corrected for confirmed functional defects, without a
redesign. Authentication, normal configured server bindings, deployed
providers and production data were not changed.

## Phase gates

| Phase | Local result |
|---|---|
| 0 Baseline | 317 tests, 81.82% combined statement/branch coverage |
| 1 Scientific correctness | 346 tests, 82.21% |
| 2 Durability & concurrency | 359 tests, 82.43% |
| 3 SDK & typed interfaces | 364 tests, 82.65% |
| 4 Orchestration & runners | 437 tests, 82.94% |
| 5 Canonical results & projections | 475 tests, 82.99% |
| 6 Reproducibility, diagnostics & performance | 500 tests, 83.11% |
| 7 UI architecture | Deferred, as requested |
| 8 AI extension authoring | 552 tests, 83.05% |
| 9 Final local validation | 583 tests passed in 120.70 s, 83.38%; +266 tests and +1.56 coverage points versus baseline |

Each prior completed phase has its own independent static and runtime review
record under this directory, including the faults corrected before advancing.
The final static and runtime sweeps were separate from the Phase 8 authoring
exercise.

## Final defect sweep

- Queue normal-exit cleanup: reproduced actual same-process-group descendant
  left running after successful leader exit; retained the leader until the
  owned group was stopped, preserving the original exit code.
- S3 listing: incomplete pagination must fail closed rather than authorize
  orphan deletion; added malformed-page and continuation-loop cases.
- Direct SDK calls: preserve legacy ordinary invocation behavior; explicitly
  managed one-shot providers can opt into POSIX process group ownership and
  timeout/normal cleanup, without escaping an enclosing managed worker group.
- Partial graph resume: persisting previously incomplete evidence must not
  promote an incomplete run to complete. Explicit replay at an appropriate
  earlier stage can recompute evidence; downstream resume cannot erase it.
- Detached Neo4j entity projection: exclude entities without an incoming canonical projection or incident KG relation; preserve relation-only endpoints. This is a query-side filter, not a destructive cleanup. Mocked transaction tests passed; no live Neo4j was available.
- Workspace journal/source failure isolation: damaged or removed journals
  and invalid primary provider manifests no longer obscure healthy sources.
  Evidence is not changed by the reader; unavailable detail returns a
  controlled error.
- UI: focus retained after timeline and trend-point keyboard navigation; incomplete orphan
  scan is explicit and disables deletion. Existing visual design retained.

## Compatibility matrix

| Interface / infrastructure | Evidence | Outcome |
|---|---|---|
| Legacy in-process adapter, v1 manifest and subprocess | Unchanged original fixtures, real Python execution and exact raw result assertions | Local pass |
| Standalone SDK, installed wheel and campaign CLI | Dependency-free clean install, installed schemas, actual offline examples, partial/completed resumes | Pass; actual no-dependency wheel install outside checkout |
| New provider and custom stage | Clean-room separate provider and graph CLI; no core changes required; enforced state/capability/response boundaries | Local pass |
| Batch/queue local CPU | Actual workers, claim fencing, timeout, cancel, retry, blocked dependency, process-tree tests | Local pass |
| SSH and Ray | Synthetic transport/actor fixtures; attempted disposable Ray CPU startup failed local GCS connection | Real deployment **not verified** |
| Local SQLite, filesystem and local tracking | Actual canonical and legacy projections, concurrent writes, failure/restart, hashes, artifacts, local MLflow/SQLite | Local pass |
| Mongo/vector/graph/S3 | Mongomock and in-memory/fake clients, exact projection plans, failure injection and repair | Live services **not verified** |
| Historical data and UI paths | Synthetic old journals, checkpoint/record fixtures, legacy URLs and current Explorer | Local pass; no production snapshot used |
| Private deployed plugin repositories/configuration | No deployed manifests, remote hosts or stores available in this workspace | **Not verified** |
| Private CI boundary | Existing check invoked with private policy hashes absent | **Not verified**, not bypassed |

## Performance and distribution

Paired synthetic 3,000-file history workload: median 229.85 → 49.81 ms,
warm 172.51 → 48.31 ms; 15,000 → 3,000 JSON parses. Cold median
247.01 → 298.06 ms, an overhead for cache/signature setup; no claim of
production capacity or snapshot isolation. Python 3.12 Linux dependency
constraints tested, not an all-platform hash lock. SDK base has zero package
dependencies; graph and Explorer remain checkout applications.

## Static and runtime verification

**Sweep 1 (static and architecture):** reviewed changed and downstream SDK,
runner, stage, persistence, history, presentation, schema, migration and CI
interfaces; independent reviewers checked stage/runner and UI contracts.
Rechecked cumulative diff whitespace, Python compile, AST parse of 229
Python sources, 20 JSON and six YAML files, JS syntax, SDK import and
storage-boundary checks, every installed schema against JSON Schema
meta-validation, local authoring documentation links, and CLI help for
main, run_node and run_campaign. All available checks passed, including
`pip check`. The architecture gate caught and corrected an earlier direct
database-driver import. No private boundary hashes were configured: the
original boundary checker was run and reported `Missing PRIVATE_IDENTIFIER_HASHES`.
No replacement or bypass was installed. No standalone external static type
checker/linter was available in the environment; typed interfaces, schemas,
AST boundaries and compiler checks were executed, not a claim of full static
type analysis.

**Sweep 2 (runtime and fault injection):** 583 full tests at 83.38%
coverage on the clean constrained Linux/Python 3.12 environment. Runner
review executed 90 broader compatibility tests plus nine final targeted
cases, including real same-session descendant handling, legacy direct
background behavior, nested opt-in cleanup and malformed pagination.
Independent graph tests ran four actual offline end-to-end cases: 11
configured stages from literature gathering through persistence, real
provider subprocesses, generated Python and real pytest validation, external
LLM and research service boundaries replaced by deterministic fixtures,
deterministic MSE winner versus advisory LLM result, explicit partial
failure, local canonical result deduplication and scoped checkpoint
replay. Tested successful recovery by rerunning the failed stage, and
non-recovery when resuming only downstream persistence.
The separate SDK-only suite passed five tests with `python -S`. A fresh
wheel and sdist were created, the wheel installed with `--no-deps` in a
new venv outside the checkout, public schema/preflight CLI worked, and
legacy MAE partial/resume, mixed Python/Node and actual local CPU batch
starters passed. Installed package dependency check passed. Real private
provider services, datasets and physical workers are still out of scope.

**Independent browser audit:** actual Chromium/Playwright, 14 passed
scenarios, zero uncaught page exceptions; 16 focused Python UI tests.
Inspected desktop 1440×900 and mobile 390×844 and 320×780. Old and strict
new data, duplicate raw run IDs across providers, divergent scientific
units/series, long labels, unknown artifacts, legacy empty views, malformed
provider, invalid primary and corrupt journal, failed/blocked prerequisite,
graph history, trend/keyboard focus, deep-link navigation, delayed response
race and 503 recovery. Actual disposable filesystem orphan removal deleted
exactly one unreferenced artifact and metadata, preserved referenced evidence,
cancelled confirmation safely and blocked deletion after incomplete scan.
HTTP 404, 400 and 503 errors were deliberately induced, not unexpected page
errors. The existing browser smoke now includes keyboard-focus and incomplete
scan regression checks in CI and passed against the final checkout. The
portable extended audit replay also passed all 14 scenarios. A separate
`Researcher_UI_Audit_Evidence.zip` contains 16 final screenshots, synthetic
fixtures, log/results, server and Playwright launch scripts.

**Deferred usability findings:** workflow placeholders push metrics below
the fold on smaller screens; raw JSON-heavy admin diagnostics; long
navigation labels truncate (full titles available in detail); Refresh can
wrap at 320 px; generic alerts. No full screen-reader/WCAG certification,
multi-browser/device interoperability matrix, or live service UI review.
These need a dedicated UI design session rather than expanding this refactor.

## Rollout and rollback

Before promoting the branch, run the private CI policy unchanged, verify each
actual provider's manifest/version and a small read-only or synthetic smoke
on each configured real host/store, with old data copies. Confirm no writers
are running during a storage upgrade or explicit reconciliation. Preserve
existing profiles, manifests, checkpoints, artifact metadata and stores.
Stop if any provider depends on undocumented raw fields or external process
lifetime not captured by the published contract; add a reviewed compatibility
adapter before enabling a new strict contract. Legacy v1 remains the default.

Do not treat a pending reservation, stale worker or uncertain external response
as permission to replay. Reconcile outstanding effects before rolling back
over a storage/journal schema change. The base commit is still available and
all staged implementation commits can be reviewed separately; do not point
older code at active new writers or unreconciled projection journals.

No merge, push, deployment, production migration or destructive operation on
real stores was performed. The owner must authorize deployment and validate
the unavailable live-integration gates before release.
