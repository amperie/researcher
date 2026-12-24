# Stage 6 independent final static and contract sweep

Review date: 2026-12-23. Reviewed integrated saved-record/composer/Ask/system
modules, fixed action-specific API clients, shell identity/lineage, existing
Python services, generated output, SDK CLI, public authoring examples,
documentation, CI and regression tests. This review exercised deterministic
local code without production data, external services, real providers,
deployments, commits or pushes.

## Confirmed bugs and corrections

| Severity | Reproduction / location before correction | Correction and regression |
|---|---|---|
| High | `ui/shell/library.ts:125–138,183–188,205–216,236–243`: campaign fallback keyed by origin and campaign ID, not profile. Alpha history campaign ID `shared` plus beta succeeded/full execution ID `shared` (beta campaign unlisted) attached beta to alpha as "External results". Reproduced directly against compiled JS. New relationship display amplified existing tree ambiguity. | Qualify campaign keys and same-origin links by profile, require verified target profile for cross-profile archive links, check declared parent ownership, and avoid arbitrary external parent selection. Compiler regression covers cross-profile collision, partly loaded listing, and explicit cross-profile review. |
| High | `ui/api/client.ts:154–169`, `ui/diagnostics/composers.ts:216–238`: mocked 200 `{handoff:{record_id:"x",source_experiment_record_id:"r"},saved_handoffs:[]}` resolved as a successful typed response without required editor fields, persisted command or matching saved item. The composer claimed the exact command was ready. Analogous malformed seed and foreign draft accepted. | Require action-specific saved fields/types, nonempty command, snippets, exact source ID, unique saved IDs, matching returned result in saved list, and optional seed draft exact profile/key and shape. Fail closed as unconfirmed on inconsistent 200; preserve edits and block blind retry. Compiler regression uses malformed/valid handoff, contradictory list and foreign/valid seed draft; dynamic tests cover rendered status. |
| High | `ui/api/client.ts:190–205`, `ui/diagnostics/management.ts:109–136`: mocked positive totals, `profiles:[{complete:true}]`, empty errors resolved as normal; UI would allow review confirmation without named scope/count/error evidence. Empty profile deletion report could appear successful. Existing core endpoint rescan protects storage, but not malformed UI consent/evidence. | Require nonempty uniquely named per-profile reports, Boolean completeness, consistent errors/counts, safe integer counts, aggregate count/error agreement, no deletion on incomplete profiles. Invalid reports enter existing scan failure/unconfirmed-delete status. Compiler regression tests malformed/mismatched scan, empty deletion, and valid responses. |
| High | `ui/contracts/management.ts:17–24`, `ui/diagnostics/composers.ts:181–188`, `core/handoffs.py:183–190,478–498`: editing an existing campaign seed omits original variant fields and earlier service defaults them to empty/zero. The canonical upsert can silently lose campaign metadata. Existing service also lacked a check that an edited existing record ID still belongs to the expected type and source run. | Existing service checks an existing ID against exact type, domain and source run for both editors. Seed edit supplies verified existing record through optional keyword-only argument, retains omitted campaign/variant and root lineage. Explicitly supplied legacy campaign fields retain old behavior; creation and wire shapes unchanged. Focused in-memory web service test edits existing nonzero campaign metadata and rejects wrong-run/type edits. |
| Medium | `ui/diagnostics/record.ts:127–136`: vector read error from `web/service.py:301–305` is a truthy object, rendered as "Present". | Explicit unavailable/error state, separate from missing or unchecked. Pure helper tested against all four statuses. |

Pre-fix reproductions used `node --input-type=module` and compiled
`web/static/ui/shell/library.js` / `api/client.js`. Scope collision output:
`scope-a [ {target:'scope-b', label:'External results', external:true} ]`.
Both mocked malformed success responses resolved rather than rejecting. All
three cases are now direct corrected regressions in
`ui/tests/compiler.test.mjs`. Line numbers refer to the snapshot before
correction; see current named functions for exact updated implementation.

## Focused gate results

- `npm run check:ui`, `npm run build:ui`: passed.
- `npm run test:compiler`: **15 passed**, including new scope, malformed
  confirmation and vector read-error cases.
- `npm run check:boundaries`: architecture check and **6 negative/positive
  tests passed**.
- `/tmp/researcher-p6-clean/bin/python -m pytest -q tests/test_handoffs.py`:
  **7 passed**, 1.71 s after preserving omitted campaign fields while
  retaining explicit legacy field behavior.

These are scoped workstream checks, not the final consolidated gate.

## Residual limitations and lower-priority findings

- **Medium, mutation uncertainty:** `ui/diagnostics/composers.ts` blocks
  same-dialog retry after failed save. Browser reload, navigation, multi-tab
  and a client abort are not server transaction boundaries. The existing
  synchronous endpoints have no general idempotency/outcome protocol. A
  direct legacy caller may still create a new explicit ID when none exists,
  intentionally retaining prior behavior. Reread-before-retry reduces
  uncertainty without guaranteeing exactly-once. A server-side protocol
  would be necessary for that guarantee.
- **Medium, preview representation:** client proposal prompt preview uses
  JS JSON insertion order and Unicode encoding; canonical Python
  `build_proposal_seed_preview` sorts keys and uses Python JSON formatting.
  Editor normalization may differ from server defaults. The locally
  generated text is a draft preview, not byte-identical saved prompt
  evidence. Persisted CLI command remains returned by the server.
- **Low, family navigation:** `ui/diagnostics/record.ts` family inspector
  exposes record IDs and MLflow links but does not provide every family
  member as a saved-record deep link; shell relationship links are available
  when independently listed and resolvable.
- **Low, docs:** public SDK quickstart signature/CLI examples in
  `docs/sdk.md` omit new optional `resource_kind` / `--resource-kind`;
  semantic authoring guide documents it correctly.

## Further observations and unverified areas

- New API methods use fixed existing route paths, encode exact profile/key,
  and cancel stale reads. No renderer gets arbitrary transport or mutation
  methods. Existing record routes and lookup/owner checks remain the
  authority; no plugin presentation authorizes a write.
- Archive Ask is bounded to the original 600-character API limit, scoped to
  the selected archive and uses inert response text and exact in-range step
  indices. It cannot prove fresh archive revision or the scientific
  correctness of a model answer. No actual external model was tested.
- Existing `/` and legacy wire shapes remain. Build drift is checked in CI
  after TypeScript and generated build gates; the strengthened boundary
  checker catches common direct transport and markup bypasses, but is not
  a hostile-JavaScript interpreter or complete dataflow proof. SDK
  `--resource-kind` is additive, with more precise `missing_reason` errors
  and no relaxation of scientific validation. CI includes the semantic
  starter and independent clean-room checks of deterministic wire, paired
  arithmetic and scoped failures.
- Full graph coverage, browser UI, visual/a11y and clean-room packaged SDK
  gates must use their own actual consolidated results. This reviewer did
  not independently rerun all suites.
- No real Mongo, Chroma, Neo4j, object store, workers, model providers,
  deployment, external provider compatibility or production concurrency were
  verified. Orphan maintenance rescans each profile immediately before
  deletion and skips incomplete profiles, but is not a globally atomic
  batch. Keep original workspace at `/` default until documented gates and
  acceptance conditions are satisfied.
