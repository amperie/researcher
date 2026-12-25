# Phase 4 — Completion of orchestration and runner controls

Continues the historical partial checkpoint in [04-orchestration.md](04-orchestration.md).

## Implemented
- Shared capability-aware execution backend interface; queue recovery reattaches instead of replaying. Opt-in strict recovery policy quarantines uncertain execution, even after subsequent cancel/resume requests. Legacy defaults and raw status remain.
- Local detached graph jobs have immutable requests, per-attempt identities, exclusive submission locks and owning supervisors; exact duplicate requests recover the same attempt. Sync jobs use crash-fenced reservations, separate generations on changed input, and unknown status on lost or unverifiable owner. Ray v2 uses actor-owned attempts, monotonic revisions, and no automatic retries. Existing v1 handles remain observable when controls cannot be verified.
- Bounded forward stage routing with declared prerequisites, evidence metadata, manifest-capped timeouts and explicit no-effect retry envelopes. Built-in routes are protected by retry limits. Preflight validates routes even on resume; director recommendation and actual choice remain separate.
- Queue workers terminate owned process groups on normal completion, cancellation and timeout on Linux/POSIX; controller-loss and guard-loss tests avoid unsafe claims that an uncertain execution definitely stopped. Deliberately detached sessions and non-POSIX process trees are outside this guarantee.

## Independent sweeps
A — static: reviewed all new orchestration and runner changes. Fixed stale run-start/skip routes, quarantine bypass via cancel/resume, busy lease ambiguity, guard-loss false cancellation, process group leaks, cross-host clock skew, omitted attempt matching, stale synchronous result after crash, and legacy submission bypass. Final independent focused suite: 83 passed; late sync owner-loss changes covered in additional runner tests and the full suite.

B — dynamic: five independent controller processes submitted the same local detached job, exited, and a fresh controller recovered exactly one effect. Separate real jobs exercised cancellation, deadline, SIGKILL supervisor, TERM-ignoring descendants, legacy observation and four concurrent synchronous callers; one effect per reservation. Independent mixed runner/queue/SSH/Ray fixture suite: 32 passed. Additional runner focused suite: 37 passed; graph/model/orchestration suite: 33 passed. Actual disposable local CPU Ray 2.61.0 startup failed to connect to its sandbox GCS; no task was launched and no Ray workers were left. Remote Ray/SSH and private provider deployment are NOT VERIFIED.

## Local gate
- Full combined suite: 437 tests passed (60.20s).
- Dependency-free SDK unit suite: 5 passed.
- `git diff --check`: clean.
- No new mandatory SDK dependencies, authentication/bind changes, UI redesign, production jobs, data migration, or deployment.
- PASS for available local execution and compatibility scope. Production release certification is still conditional on independent testing against the actual installed plugins and authorized external stores/workers; do not treat mocks as deployment certification. Retain the previous commit for rollback; do not replay unknown attempts automatically.

Combined branch/statement coverage: **82.94%**; baseline 81.82%. Broad independent plugin compatibility fixtures: 84 passed.
