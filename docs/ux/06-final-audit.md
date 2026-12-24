# Final UI implementation and release audit (2026-12-23)

## Scope and decision

Development branch: `refactor/compatibility-staged`. The prior backend refactor
remains in the ancestry; the normative specification was cherry-picked into
this branch (upstream commit `96a0e6831e6b1f4e20fe609878606ad4395455b7`).
No external plugin repositories, production data or results, network/auth/listener
settings, deployment, or expensive scientific runs were changed. Local commits only.

**Release posture:** opt-in at `/ui`; original workspace `/` remains default
and working rollback. No database conversion or plugin rewrite is required.
Do not infer authorization to replace the deployed interface or deprecate legacy
routes. Compatibility was exercised using disposable data and real subprocess
providers; configured external deployments are **NOT VERIFIED**. No real operator
study or manual screen-reader certification was performed.

## Stage gates

| Stage | Evidence |
| --- | --- |
| 0 Inventory | [Static inventory](00-static-inventory.md), [dynamic baseline](00-dynamic-baseline.md); 583 baseline Python tests |
| 1 Information architecture | [Product design](01-product-design.md), task priorities, alternative layouts/wireframes |
| 2 Contracts | [Contract gate](02-contracts-gate.md), [static contract](02-static-contract-review.md), [adapter/host review](02-static-adapter-host-review.md) |
| 3 Engine | [Checkpoint](03-engine-checkpoint.md), [static engine](03-static-engine-review.md), [dynamic shell](04-shell-dynamic-review.md) |
| 4 Migration | [Parity gate](04-migration-gate.md), [management review](04-management-review.md), [dynamic shell](04-shell-dynamic-review.md) |
| 5 Verification and AI authoring | [Authoring gate](05-authoring-gate.md), [clean-room author report](../../examples/extensions/semantic-cleanroom/AUTHORING_NOTES.md) |
| 6 Final audit | [Visual critic A](06-visual-critic.md), [task critic B](06-task-critic.md), [static](06-static-final-review.md), [adversarial](06-dynamic-final-review.md) |

Stages 3/4 implementation and review activities overlapped; subsequent integrated
regression gates were executed. Final independent sweeps reproduced integrity
issues despite prior tests passing: cross-profile campaign linkage, false save
acknowledgement, malformed orphan reports, pending mutation loss during browser
navigation, omitted campaign variant metadata lost on seed update, malformed
listing resilience, and keyboard/scroll continuity. Corrections enforce scoped
identity, validated response shape, source ownership, preserved omitted metadata
(and legacy explicit update behavior), and fail-closed mutation status. Back/Forward
must not silently abandon an ongoing write. Actual page leave has a browser
confirmation and interrupted-write session warning; forced browser shutdown or
disabled session storage cannot be fully recoverable. Verify before retrying.

## Architecture and compatibility

- Versioned presentation schemas/catalog, generated types, strict validation and
  deterministic intent/priority layout, with 18 registered semantic components.
- Pure compiler, registry, reusable renderers, diagnostic tools, scope-aware client
  and shell. Mechanically enforced dependencies, registration, runtime validation,
  CI and negative checks. No arbitrary plugin HTML, JS, custom UI or action URL;
  no model call on ordinary rendering. Localized errors and original evidence.
- Optional native capability through unchanged subprocess SDK/wire. Old Explorer,
  journal, history, execution, artifact and record evidence mapped by adapters.
  Unknown units, directions or scientific comparability remain unknown.
- Existing REST operations, old UI assets and default intact. Framework-owned
  record editors, explicit archive Ask and maintenance confirmations; no implicit
  scientific launch. New binding validates exact ownership on existing saved edits.
- Clean-room AI author used installed public SDK/docs/catalog/template only and
  integrated independent PM2.5 calibration without framework edits. New components
  require the explicit proposal/catalog/schema/registry/tests extension process.

## UX evidence

Both independent critic passes measured **86.25/100** (threshold 85, every
dimension at least 3/4), with no critical/high observed interaction/design finding.
Independent code/adversarial work did identify high defects, fixed and retested
as recorded above. Actual screenshots and DOM inspected across desktop, laptop,
tablet, 390px and 320px mobile. Task critic recalculated evidence and traversed
historical workflow, blocked queue, saved edits, archive citations and safe
System review. Scores are original critic measurements, not invented post-fix
scores. Heading ordering and desktop search/selected row visibility corrected.

Remaining moderate/low UX refinements: important caveats can fall below the
initial viewport; raw legacy and repeated partial state information can be dense;
some unavailable prerequisite identities are opaque; date/number formats could
be more consistent; certain table artifacts still need structured JSON inspection.
No scientific value or limitation is invented. Retain the original UI while
operators assess the new interface with actual deployments.

## Verification and unverified integrations

| Check | Observed result |
| --- | --- |
| Full Python backend, SDK, provider, runner, navigator and API suite | 735 passed, 156.88s; combined statement/branch coverage **84.67%** (80% unchanged floor; 83.37% baseline) |
| Dependency-free SDK | 5 passed |
| Final TypeScript compile/type drift and dependency checker | Passed; 6 boundary checker tests, 15 compiler/registry/API checks |
| Independent dynamic correction sweeps | 25/25 (44.5s), 2/2 scroll/pagination (11.4s), 14/14 adversarial and acceptance (40.7s) |
| Final post-fix consolidated Playwright suite | **59/59 passed (2.2 min)**, including all 9 adversarial regressions, 8 visual comparisons and accessibility/keyboard checks |
| Prior integrated browser rerun | 58/58 passed (2.0 min); additional malformed-listing regression added after this run |
| Reviewed visual baseline capture | 8/8 at 1440, 1024, 768, 390, 320px, native gallery, mobile Ask and System dialog |
| Original workspace actual offline browser smoke | Passed (Explorer smoke passed) |
| Packaged SDK, installed wheel, independent new provider | Passed capability/schema/CLI checks, all four actual subprocess views, strict negative checks and browser host integration |
| UX independent critics | Visual 86.25/100, task 86.25/100 |
| Real GitHub Actions and private repository boundary check | Not run: remote Actions not invoked; local boundary checker requires configured private hash environment variables. Original check remains in CI. |

All available local gates passed; external deployment and remote-private gates remain unverified. All commands
performed locally; Playwright 1.57.0 and Chromium 143.0.7499.0, Python 3.12
isolated graph/test environment. Coverage command used temporary HOME, DEV_ROOT,
execution queue, journals, profiles, empty external explorers, and inaccessible
local Mongo/Chroma addresses; no remote calls or write to real services.

Reproduction from checkout with the test dependencies installed:
```sh
python -S -m unittest discover -s tests -p test_sdk.py
python -m coverage run -m pytest -q tests navigator
python -m coverage combine
python -m coverage report --skip-covered
npm ci
npm run check:generated
npm run check:ui
npm run build:ui
npm run check:boundaries
npm run test:compiler
npx playwright install --with-deps chromium
npm run test:ui
python tools/run_browser_smoke.py
python examples/extensions/semantic-cleanroom/check.py
```

No real Mongo, Chroma, Neo4j, MinIO/object-store, MLflow, external execution
worker, external model/Ask service, configured external plugin deployment,
production volume/load or concurrency was verified. Existing storage/queue
behavior was exercised in isolated real filesystem/journal/queue and disposable
service fixtures. Coverage and compatibility guarantees are not weakened.
The UX test matrix uses Chromium and axe WCAG 2/2.1 A/AA checks plus keyboard
focus and heading-order; Firefox/WebKit and assistive devices remain unverified.
Real operator performance/latency and deployment-specific UI parity remain
rollout checks, not claims based on disposable fixture timing. Remaining
concurrency limitation: no exactly-once mutation guarantee after a connection
failure or force-quit; preview is draft text and server's persisted normalized
prompt may differ. Family subviews do not deep-link every record unless an exact
independently listed scope is available. Citation labels may include the returned
AI title but navigation is bound to actual archive and in-range coordinates.

No mandatory remote-only test was fabricated. Push and deployment decisions
are left to the owner. No new provider-side work is required for legacy plugins;
see the optional native migration contract and retained rollback route.

See the [follow-up release audit](07-followup-release-audit.md) for additional
static/adversarial sweeps, measured UI performance and rendered usability tests.
