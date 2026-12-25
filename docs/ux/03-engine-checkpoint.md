# Stage 3 — opt-in engine checkpoint (2026-12-23)

**Status: implemented and tested preview; not final functional parity or release
approval.** Stages 0, 1 and 2 were committed separately after their documented
gates. At this checkpoint, the user requested all current changes be committed
locally, with manual push later. No remote push, deployment, database reset,
external plugin change, or costly experiment has been performed. Original
workspace stays at `/`; new preview at `/ui` in the main and custom navigator app.

## Delivered

- Strictly typed deterministic compiler, explicit 18-component registry, shared
  design primitives and responsive shell; source-scoped selection, library/tree,
  search/filter, deep links, workflow selection, original/state/changes evidence,
  revision-bound artifact preview and predictions, recovery and focus.
- Separate legacy and native provider rendering through additive presentation
  endpoints. Unknown or partial presentations preserve valid sections and
  original data; no frontend plugin bundle or action execution is inferred.
- Legacy handles with spaces and Unicode safely supported; hidden-only references
  cannot authorize artifact access. Current original evidence is explicitly a
  fresh source read; only the artifact read is presentation-revision-bound.
- Mechanically checked frontend layer dependencies and inert renderers; generated
  contracts, TypeScript build and checked-in compiled assets; CI additions to
  enforce build drift, boundaries, compiler and browser tests. CI configuration
  has not been run on GitHub.
- Playwright tests use the real application API, isolated journal/history/local
  queue/filesystem, real subprocess providers and synthetic record/archive/service
  fixtures. No live external service or model is required.

## Evidence and sweeps performed

| Check | Observed |
|---|---|
| Full Python graph, backend, SDK and navigator suite | 728 passed in 149.84s; branch coverage 84.57%, unchanged from Stage 2 final measurement |
| Dependency-free SDK unit tests | 5 passed |
| TypeScript build, generated drift, architecture checker | Passed |
| Pure renderer/compiler tests | 7 passed |
| Real Chromium Playwright suite | 23 passed, 39.9s (Chromium 143.0.7499.0, Playwright 1.57.0, actual local executable via CHROME_BIN) |
| Browser shell and renderer | duplicate scoped IDs, legacy hash, back/forward, superseded detail, source isolation, all 18 models, invalid partial and root fallback, unavailable artifact |
| Diagnostics | prediction filtering/download, state/changes/original, stale and forged refs, late async response, visible/hidden ref authority |
| Automated browser accessibility | 6 cases, no WCAG 2/2.1 A/AA axe violations in tested screens; keyboard focus/escape verified |
| Visual regression | 5 checked screenshots at 1440, 1024, 768, 390, 320px; baselines encoded as tracked text to respect the existing binary boundary |
| Actual original UI smoke on disposable evidence | Passed |
| GitHub Actions and real configured external plugins | Not run/not available |

The authors conducted targeted independent workstreams and static/dynamic
reviews of renderer, shell and diagnostics. Confirmed issues fixed included
scope/reference ambiguity, section-local fallback, missing/hidden reference access,
legacy Unicode handles, late responses, late listing metadata, dense visual
hierarchy and singular source alert wording. Root visually inspected all five
baseline screenshots and tightened spacing so the primary comparison appears
earlier at 1440px. This is not a substitute for the specification's two independent
end-to-end UX critic passes. On narrow screens the stacked header/actions consume
substantial space and quantitative outcomes are below the initial viewport;
on desktop narrower list filters truncate selected option labels. These are
documented potential usability refinements, not concealed as a visual pass.

## Remaining gates

- Finish independent cross-layer Stage 3 architecture review, including negative
  checker tests and registry extension enforcement. Complete Stage 4 migration
  of saved record/handoff/seed/edit/snippet tools, archive Ask, system
  maintenance/admin, richer verified lineage links and full workflow parity.
  The current preview intentionally hides record/Ask actions and disables System.
  Those functions remain accessible in the original workspace. Do not switch root
  default or claim complete parity.
- Complete Stage 5 public SDK/provider/extension documentation and standalone
  clean-room AI extension-authoring exercise, integration and contract testing,
  final CI drift verification. Public v1 contract and starter already exist;
  the independent clean-room exercise remains outstanding.
- Stage 6: independent visual hierarchy/accessibility heuristic and actual task
  completion UX critiques, full usability acceptance, final end-to-end tests,
  independent static and adversarial sweeps, regression and coverage gates,
  final audit. Verify live external deployments only when credentials/configured
  providers are available; do not assert untested integration compatibility.

No known test failure remained in the executed checkpoint suites. This is an
intermediate development commit, not a declaration that the comprehensive
specification has been fully implemented.
