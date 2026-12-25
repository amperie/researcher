# Stage 3 independent static engine/contract review (2026-12-23)

Scope: source graph, renderer/registry, stale-declaration defense, typed host
list/link projection, and legacy evidence normalization. Reviewed independently
from the shell/diagnostics authors, against the normative specification and
public v1 schema/catalog. This is a development architecture audit, not a
production/integration claim; the original workspace, plugin contract, and
provider repositories are unchanged.

## Confirmed findings and fixes

| Severity | Reproduction / observed flaw | Correction and regression |
|---|---|---|
| High | `const send=fetch; send(...)`, destructured transport globals, CommonJS `require`/import alias, or a handwritten script in served UI could evade the previous source-directory-only boundary check. | Check all potential runtime source and matched compiled executables, fixed-relative registered TS resolution, pure-layer transport/navigation/storage global references and computed members, forbidden runtime-code/markup and active-element creation, and the sole registered HTML entry script. Six isolated positive/negative boundary tests run in `npm run check:boundaries`. |
| High | A provider status marked partial/unavailable/failed etc. could be context/on-demand while a primary finding appeared without the qualification; a required intervention could likewise be hidden. | Application compiler promotes critical status and required intervention to visible primary layout without altering provider models or input. Tested diagnostic/on-demand and required/advanced declarations with unchanged source object. |
| High | The legacy Explorer previously listed metrics across saved trials. New adapter exposed only current-stage metrics and original data behind navigation. Existing v1 hints declare series/ratio/unit/trend, but no shared protocol or objective. | Expose explicit recorded-value tables across the selected loop; preserve distinct formats and denominators, exact stages via selection-only scoped refs, observed statuses, missing entries and previously excluded-from-trend markers. No inferred line, delta, ranking or baseline. Alias collisions cannot overwrite separate metrics. Existing model/size bounds remain explicit. |
| Medium | Negative, Boolean, unsafe-integer and duplicate child stage indices could be listed as links; malformed non-list `trials` could discard a healthy parent row or invalidate unrelated native link resolution. | Isolate malformed child collections and reject invalid/duplicate indices, keep parent/healthy scoped rows, retain bounded ambiguity-safe native link resolution. Added real wire and typed route adversarial regressions. |
| Medium | Equal-priority primary values followed finding prose, increasing the delay before measured scientific evidence appeared on narrow screens. | Canonical layout orders status/intervention then objective, measured comparison, finding/hypothesis. Explicit provider priority is preserved except critical-risk visibility policy above. Regression checks exact ordering; separate visual/usability pass validates rendered result. |
| Medium | Some stale/incompatible response declarations could pass client defensive checks with unsupported scientific target bounds, unsupported claims lacking evidence or a form tied to an action that did not refer back to it. | Validate target measurement domain/range, claims with required evidence, recorded progress integer/completion bounds, form/field uniqueness and mutual input/action binding. Reject affected models while preserving valid siblings. Server remains authoritative and complete runtime schema validator. |
| Medium | A nonzero metric change rounded to “+0.000” or “-0.00%”, contradicting a correct better/worse direction label. | Nonzero change below display precision is rendered in scientific notation instead of false zero. Exact scientific comparisons remain unrounded. Added tiny change regression. |
| Low | Registry labels had two separately maintained authorities; generated catalog and rendered registry set agreement was not explicitly asserted. | Exhaustive registry label dispatch; compare registry keys against generated catalog and all fixture labels. |
| Low | The legacy settings disclosure and fallback saved-state fields were available only via original raw diagnostics when no obvious evidence panel existed. | Preserve explicit settings name/state and fallback “Recorded fields” as exact bounded read-only evidence; no fabricated fields. |

## Checks and limitations

- The TypeScript source/compiled build, catalog-aware compiler tests, and actual
  architecture check with isolated negative cases were run locally. See final
  stage gate for the consolidated post-merge results.
- The independently scoped Python adapter and real subprocess host suites were
  run against temporary isolated storage. New regressions exercise explicit
  stage selection, malformed child collection and alias/denominator separation.
- The existing legacy metric display used previous values with matching labels
  or denominator and sometimes inferred identities from raw key naming.
  Those signals cannot scientifically certify comparability. We deliberately
  retain values with an unknown comparability qualifier, not unsupported
  trend claims. Declared native comparable series continue to render as lines.
- Group, output and execution-event data remain available in original evidence
  and typed read-only evidence references; code/settings are never executed by
  the renderer. Old filename-only prediction metadata without a safe existing
  retrieval route remains explicit unavailable, rather than inventing one.
- AST checks enforce common architecture violations and script/source drift;
  they are not a hostile arbitrary-JavaScript interpreter or full dataflow
  proof. Runtime provider JSON schema validation and host capability checks
  remain mandatory. CI checks generated output drift separately. No arbitrary
  external plugin executable is loaded by the renderer.
- Browser execution, complete system/record/Ask workflow migration, external
  deployed provider integration, and two separate real visual/task audits are
  not certified by this static review; consult later gate records.
