# Follow-up release audit (2026-12-23)

Scope: `refactor/compatibility-staged`, starting at `fd37cfa`. This is a
follow-up to the [final migration audit](06-final-audit.md), not a new product
or protocol version. The user authorized publication of this branch after
testing; no merge into main or deployment was authorized. The legacy workspace
remains the default at `/`, and the new interface remains opt-in at `/ui`.
No changes to external plugins, real datasets, scientific results, authentication,
listeners, runner providers, or deployment.

## Sweep A: static architecture and contract review

Re-reviewed host-client identity and link contracts, semantic compiler and
action lookup, legacy list grouping/filtering, preferences, DOM construction,
and release gates. Confirmed:

| Finding | Severity | Resolution |
| --- | --- | --- |
| Nested JSON objects in campaign IDs or searchable legacy fields could throw on implicit string coercion. | High: healthy workspace could become inaccessible | Only coerce explicit scalar values; scalar array tags remain searchable. |
| Detail response metadata could include malformed/null issues, record links or ambiguous resource links, or claim the wrong semantic resource. | High: rendering/navigation integrity | Check canonical scope/semantic identity, view and required flags; quarantine invalid optional metadata and duplicate refs. Preserve valid presentation and evidence; wrong identity is rejected. |
| Evidence lookup and action authorization re-read unvalidated raw models, independently of the rendering compiler. | High: a healthy evidence action could crash in partially invalid document | Use validated render-plan sections, action and evidence maps, while retaining server revision/scope rechecks. |
| Root non-ready state reason was not checked by the browser compiler and could throw on rendering. | High: fallback could be lost | Require a valid reason for non-ready state, avoid raw-object coercion in shell notices, show explicit fallback and original evidence. |
| Campaign hierarchy cycle detection and per-row selected-state lookup could repeatedly traverse the same tree/list. | Moderate performance / robustness | Index roots and depths in one parent-graph walk, deduplicate relationship edges using sets, compute selection once, and fall back to a readable flat list for hierarchy depths exceeding 20. Exact links and filters remain. |
| Untrusted stored UI navigation preferences could contain invalid shapes/values. | Low | Keep only boolean entries in a null-prototype preference map. |

The prior malformed legacy campaign crash was reproduced directly using
`fd37cfa`'s emitted JavaScript (TypeError: cannot convert object to primitive
value). The two new compiler tests for deep/cyclic hierarchy and reachable
evidence exercise 5,000 rows and corrupted declarations; root state validation
has a further compiler regression. Do not infer defensive client checks
substitute for server-side contract validation.

## Sweep B: dynamic and adversarial regression

Ran real Chromium against the disposable ASGI application with actual provider
subprocesses, stored fixture records, archive and execution queue. New
adversarial cases intercept only fixture responses: non-scalar metadata survives
search, invalid optional detail metadata retains valid evidence, wrong semantic
identity is rejected and retry recovers, invalid root state reason retains
original evidence. Existing regression scenarios cover Back/Forward during
pending saves, missing and duplicate evidence, malformed mutation reports,
stale responses and keyboard focus after list expansion. No real write or
execution performed.

## Performance audit

Reproducible Playwright test: `ui/tests/performance.spec.ts`. Measurements use
elapsed monotonic time between test action and visible/asserted completion, not
browser network-only latency. Actual cold load uses three separate browser
contexts; six switches, three evidence opens, three searches. Stress scenario
injects 5,000 extra synthetic rows at the browser listing boundary and exercises
normal filtering and pagination; **not** a 5,000-row backend/storage load test.
Chromium 143 headless, disposable local backend, shared host; small samples and
jitter preclude an SLA or statistically strong percentile claim.

Focused and final integrated runs, milliseconds (median unless otherwise stated):

| Measure | Prior build | Focused after fixes | Final integrated run |
| --- | ---: | ---: | ---: |
| Cold selected overview | 1251 | 1230 | 1187 |
| View switch | 347 | 253 | 255 |
| Artifact open | 265 | 236 | 228 |
| Search (normal fixture) | 62 | 49 | 35 |
| Initial 5,000-row listing (one observation) | 1462 | 1327 | 1297 |
| Search (5,000 extra rows) | 50 | 29 | 35 |
| Expand results (5,000 extra rows) | 289 | 182 | 180 |
| Maximum measured browser long task | 119 | 101 | 77 |

Expanded listing remained 320 rows and 2,769 DOM elements, no page overflow.
On the final integrated run, stress search median improved 30%, expansion
median 38%, and longest observed main-thread task fell from 119 to 77 ms.
The earlier integrated run had cold median 1457 ms and stress expansion median
220 ms, illustrating run-to-run variance. Long tasks
above 50 ms remain and timings vary; full-list sorting/filtering, very large
relationships, network/storage latency and concurrent production workloads need
separate profiling. Existing UI gate now includes both repeatable performance
smokes, with conservative regression budgets (not performance guarantees).
No visual baselines modified.

## Usability and visual audit

Fresh rendered screenshots manually inspected: 1440×900 transit comparison,
keyboard-opened evidence modal, blocked run, and 390×844 mobile overview and
archival workflow. The scripted tests reproduce three tasks and capture
screenshots in the ignored Playwright results directory. Focus restoration and
no horizontal page overflow were checked. WCAG 2/2.1 A/AA axe checks returned
zero violations on the audited screens/dialog. The full suite additionally
checks heading order, responsive widths 320–1440, all registered components
and eight prior reviewed visual baselines.

| Task (relevant starting screen) | Interactions | Focused elapsed | Final elapsed |
| --- | ---: | ---: | ---: |
| Explain candidate vs baseline, inspect original held-out errors by keyboard | 1 | 216 ms | 204 ms |
| Find blocked execution, identify prerequisite condition | 2 | 216 ms | 131 ms |
| Recover from no mobile search hits, select archived run, inspect workflow | 3 | 806 ms | 988 ms |

Times measure automated interaction completion, not human comprehension. Outcome
has clear objective, values (1.25 vs 4.00 minutes), direction, delta, sample
count and provenance; selected item is visible on desktop. Drawer recovery and
mobile scoped stage controls work. Remaining moderate UX issues from the earlier
review are visible: scientific qualification may be below the first fold, the
evidence inspector displays raw JSON rather than a table for some artifacts,
and the top mobile region can be dense (relationship + stage controls). No
critical/high visual or task issue found on these fixtures.

Observed rubric (normative §8.4): orientation 3/4, accuracy 4/4, task 4/4
for these short tasks, visual clarity 3/4, consistency 4/4, accessibility 3/4,
responsive behavior 4/4, recovery/evidence 4/4 = **91.25/100** on the narrower
follow-up task set. This is one reviewer assessing actual screenshots and
script-driven tasks, not independent human participants or a replacement for
the two earlier independent 86.25/100 critiques. Accessibility is not certified.

## Final verification

| Gate | Actual observed result |
| --- | --- |
| Python backend, navigator, SDK, API and provider tests | 735/735 passed in 142.13 s; combined coverage 84.67%, above unchanged 80% gate |
| Dependency-free SDK | 5/5 passed |
| Generated types, TypeScript check and build | Passed |
| Dependency/inert registry boundaries | 6/6 passed |
| Compiler, model catalog, API and pure library unit checks | 18/18 passed |
| Focused browser follow-up | 15/15 passed in 34.9 s |
| Integrated browser suite before final root-state correction | 65/65 passed in 2.2 min |
| Final consolidated browser suite (after all corrections) | **66/66 passed in 2.1 min**, including all 12 adversarial cases, performance and usability, 8 visual comparisons, accessibility |
| Old explorer actual browser smoke | Passed |
| All six public extension examples and both profile preflights | Passed: mixed, batch, stage, domain, semantic, clean-room; independent SDK/wire compatibility |
| Offline MAE example, campaign CLI help, old JS syntax | Passed |
| Private repository boundary and remote CI | Not verified locally; private hash variables are provided by repository CI; checker and workflow unchanged |

The local browser run uses actual disposable app/API and subprocess fixtures;
backend graph tests run in isolated HOME, journals, profiles and execution
roots. No live configured plugin, external worker, external LLM/Ask service,
Mongo/Chroma/Neo4j/MinIO/MLflow production deployment, Firefox/WebKit,
physical assistive device or real operator study was tested. No claim of
production compatibility/latency or certification. Publish only this branch;
remote Actions results must be checked separately. Retain legacy rollback
until deployment-specific acceptance.

Re-run with the commands in [06-final-audit.md](06-final-audit.md). For the
focused audit, use `npm run test:ui -- final-adversarial followup-usability performance`.
The perf and usability tests run automatically inside the full browser gate.
No new test threshold or existing coverage requirement was weakened.
