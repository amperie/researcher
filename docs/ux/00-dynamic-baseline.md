# Stage 0 independent dynamic characterization

- Checkout: `/workspace/scratch/d3b572adf54f/researcher-work`, HEAD `3fa8900` (Document AI-first declarative UX architecture and plugin migration). Initial and final source status clean; no source edits made by this sweep.
- Read `AGENTS.md` and `docs/ux-engineering.md` (particularly normative compatibility/testing and characterization gate). Actual existing UI, not proposed declarative engine.
- Environment: `/tmp/researcher-p6-clean/bin/python` (previous clean constrained Python 3.12 graph/test environment), `/tmp/researcher-browser/chrome-wrapper` and actual local Chromium via Playwright. No production Mongo/Chroma, external plugins, remote hosts, GPUs/model calls or destructive real operations. Synthetic fixture servers bound only to loopback and terminated after runs.

## Baseline regression, test coverage, SDK and legacy routes

Fresh isolated test environment:
```sh
out=/tmp/ux-stage0-tests-2AOPcD6A
# HOME, DEV_ROOT, RESEARCHER_EXECUTION_HOME, RESEARCHER_JOURNALS and
# RESEARCHER_PROFILES pointed at disposable subdirectories of $out.
# RESEARCHER_EXPLORERS and RESEARCHER_PRIMARY_EXPLORER empty.
# MONGO_URL=mongodb://127.0.0.1:1/?serverSelectionTimeoutMS=100
# CHROMA_HOST=127.0.0.1 CHROMA_PORT=1, COVERAGE_FILE=$out/.coverage
P=/tmp/researcher-p6-clean/bin/python
"$P" -m pip check
"$P" -m coverage run -m pytest -q tests navigator
"$P" -m coverage combine
"$P" -m coverage report --skip-covered
```

All commands exited 0. `pip check`: No broken requirements found.
**583 passed in 115.87s; combined branch/statement coverage 83.37%** (above 80% floor; prior final report 83.38%, minor independent fixture/environment coverage variation).
Logs: `/tmp/ux-stage0-tests-2AOPcD6A/{pip-check.log,pytest.log,coverage-combine.log,coverage.log}`. Includes pre-existing SDK, graph, legacy v1 wire/CLI, runner, storage, REST, provider, E2E fixture and regression tests. No skipped/failing tests reported.

Original historical browser smoke:
```sh
CHROME_BIN=/tmp/researcher-browser/chrome-wrapper /tmp/researcher-p6-clean/bin/python tools/run_browser_smoke.py
```
Exit 0, **Explorer smoke passed**, actual local application and offline example campaign in a fresh journal. Log `/tmp/ux-stage0-browser-smoke.log`.

## Independent realistic browser replay

```sh
PYTHON=/tmp/researcher-p6-clean/bin/python CHROME_BIN=/tmp/researcher-browser/chrome-wrapper \
 /tmp/p9-audit-package/replay.sh "$PWD"
```
Exit 0. **14 scenarios PASS, zero uncaught page errors**. Replay copied test-only fixtures to a new directory at `/tmp/researcher-ui-audit-QA41VnRD`. Logs, actual `runs.json`/audit-results.json and screenshots retained there. `/tmp/ux-stage0-replay.log` records command output. Actual workspace/admin HTTP routes; in-memory mongomock, mock vector IDs and no-op graph for admin only; real disposable filesystem artifacts/spool and orphan cleanup. Four actual local subprocess providers from sanitized fixture, not deployed providers. Five existing graph-history snapshots, queue SQLite/jobs and journal SQLite opened from copied fixtures. All intentional 404/400/503 errors were asserted, not unexpected findings.

| Fixture/UI flow | Observed result |
|---|---|
| All runs and duplicate provider IDs | 11 API rows: 2 queue (failed parent, blocked child), 3 graph history families (recorded rainfall, protected-payload failure, wrong-numeric-type failure), 4 provider rows (rain, soil, legacy weigh station, invalid view), 2 journals (example/campaign); namespaced duplicate synthetic-gauge IDs isolated. |
| Missing primary provider and corrupt journal | Both warnings surfaced; healthy routes remained usable; corrupt detail 404. |
| Rainfall strict view | Units, labels, comparative metric evidence and artifact preview shown. Unknown artifact returns 404 and controlled missing-evidence message. Modal Escape focus returned to link. |
| Soil strict view | Different domain metrics, long title, no cross-provider metric/artifact contamination. |
| Historical permissive v1 provider | Existing score and empty evidence rendered. Invalid strict provider controlled detail error. |
| Queue failure/dependencies | Failed prerequisite and blocked child distinct; issue filter excludes normal journal. |
| Actual graph history | Profile-scoped extension evidence visible. |
| Journal | Trends, file preview, keyboard timeline; chart button and next-step focus observed. |
| Asynchronous race/error | Delayed stale response cannot overwrite newer selection; injected failed request recoverable by Refresh. |
| Narrow mobile | 390×844 and 320×780; Browse drawer, keyboard focus, filter, dismissal/selection, no horizontal overflow. |
| System maintenance | Actual scan/delete only disposable orphan; preserved referenced artifact; malformed confirmation rejected; incomplete/503 scan reported and delete blocked. |

16 current screenshots:
- Desktop 1440×900: `desktop-rainfall.png`, `desktop-soil.png`, `desktop-artifact.png`, `desktop-missing-artifact.png`, `desktop-legacy-empty.png`, `desktop-malformed.png`, `desktop-blocked.png`, `desktop-history.png`, `desktop-journal-state.png`, `desktop-admin-scan.png`, `desktop-admin-deleted.png`, `desktop-admin-incomplete.png`.
- Mobile: `mobile-browse.png`, `mobile-soil.png`, `mobile-soil-metrics.png` (390×844), `mobile-soil-320.png` (320×780).
Located in `/tmp/researcher-ui-audit-QA41VnRD/`. Baseline observation from screenshots: run rail, source alerts, status/count summary, workflow strip and event navigation precede the primary evidence; the rainfall comparison itself begins below the initial 900px viewport. Mobile long title wraps without horizontal overflow, but consumes much vertical space before metric values. These are design characterization observations, not proof of a human usability outcome.

## Performance (disposable synthetic workload)

Second isolated copied fixture with the same actual application, loopback server, Playwright Chromium, 11 current run rows and five history snapshots. No heavy workload. Sequential seven samples per operation after a first request; API round-trip includes full body read, browser timings include navigation/render or click/request until selected-run header/preview is ready. The UI timings are end-to-end local observations, not browser-only paint metrics. No provider/database network. Small n=7 means p95 is effectively the maximum; report it as illustrative only. Earlier test run finished before timing to reduce contention; other unrelated workspace activity may still influence host timing.

Command: `/tmp/ux-stage0-perf-o7x7bMhI/run.sh "$PWD"`, exit 0. Harness and raw results in `/tmp/ux-stage0-perf-o7x7bMhI/{perf.mjs,run.sh,metrics.json,server.log,perf.log}`. Log `/tmp/ux-stage0-perf-run-2.log`. First attempt failed only after desktop measurements because our harness clicked the hidden desktop All Runs control on mobile without opening Browse; corrected the harness (not application source), reran successfully. Earlier replay independently exercised mobile. This is not an application regression finding.

| HTTP endpoint / fixture | First ms | Repeated median ms | Repeated p95/max ms | Response bytes |
|---|---:|---:|---:|---:|
| workspace all | 156.8 | 154.6 | 215.4 | 3563 |
| workspace live | 198.5 | 165.6 | 186 | 1334 |
| workspace page limit=5 | 254.6 | 199 | 239.3 | 1890 |
| native strict provider detail | 58.3 | 68 | 100 | 905 |
| legacy provider detail | 49 | 43.8 | 47.2 | 514 |
| graph history detail | 18.4 | 15.9 | 17.7 | 52974 |
| journal detail | 14.8 | 15.2 | 18.3 | 85004 |
| failed queue detail | 3.2 | 3 | 5.5 | 1431 |
| provider artifact | 54.7 | 68.6 | 82.1 | 164 |

| Browser task | First ms if measured | Repeated median ms | Repeated p95/max ms |
|---|---:|---:|---:|
| desktop navigation → all-runs list usable | 405 | 311.6 | 344.7 |
| desktop row click → rain detail ready | — | 142.7 | 212.3 |
| desktop row click → soil detail ready | — | 131 | 144.8 |
| desktop row click → journal detail ready | — | 90.6 | 116.6 |
| desktop artifact link → preview ready | — | 125.4 | 151.7 |

All measured HTTP endpoints returned 200. Legacy unpaginated workspace response exact top-level keys `runs, alerts`; cursor pages limit 5 traversed 5+5+1 unique rows and final null cursor. Live feed remained available. Provider strict/legacy evidence, graph history, journal, failed queue, and provider artifact detail round-trips independently measured. Browser performed 7 iterations each and final mobile drawer/overflow check; zero uncaught page errors. The prior audit also exercised explicit 404s/control/error routes. Default list currently gathers all providers before paging; on small workload optional pagination does not provide a latency gain. History/journal detail bodies are much larger than provider view bodies; future design should preserve inspectable evidence without assuming all bytes must be visually rendered at once.

## Gate conclusion / limits

Stage 0 dynamic characterization **PASS**. Mandatory full suite/coverage threshold, original browser smoke, realistic multi-source fixture replay, and representative latency instrumentation all passed. No source changes or production-side mutation. Captures describe exact current checkout. They do not verify production data, live Ray/SSH/GPU/deployed provider compatibility, arbitrary screen-reader behavior, general accessibility conformance, human usability or large-scale/remote-service performance. A separate static route/workflow inventory/architecture sweep and visual/design critic should inform stage boundaries. The new declarative UI is not yet implemented, so this baseline does not claim new-engine parity.
