# Independent SDK author exercise

Scope: authored only inside the separate provider directory, using the installed public wheel, the copied SDK/extension docs, schema, catalog, fixtures and standalone starter. No framework implementation, host routes, tests, browser or other providers were opened; the provider uses standard-library Python only and the standalone check uses documented SDK functions.

## Information architecture worksheet

Researcher reviewing an air-quality calibration wants to determine whether the candidate lowered error on the same held-out observations and what should happen next. All views are read-only, no provider actions are declared, navigation and rendering belong to the host. Evidence should be traceable in one scoped action without a custom chart or dashboard. A small descriptive table is better than a trend chart: the six rows are not a time series, and method error comparisons are not outcomes from real deployments.

| View / datum | User question | Source / transformation | Priority & existing intent | Missing behavior / qualification |
|---|---|---|---|---|
| Overview / objective | What was compared? | Paired synthetic protocol | Primary · understand_objective | No claim beyond the fixture. |
| Overview / finding | Did correction help? | Deterministic paired absolute-error arithmetic | Primary · understand_finding | Inconclusive if measurements cannot be established. Synthetic limitations remain prominent. |
| Overview / MAE | How much error, in which units/direction? | Arithmetic mean; candidate against raw baseline on identical six references | Primary · compare_outcomes | Null plus reason and unknown comparator, not zero or a winner. |
| Overview / decision | What should happen next? | Proposed independent real validation | Context · understand_decision | Not approved or executed; no provider action. |
| Workflow / events | What is recorded versus planned? | Fixture readings, derived summaries, proposed field check | Primary · track_workflow | Explicit observed flag; no inferred execution or dates. |
| Evidence / method summaries | Do mean and worst errors agree? | Mean and maximum absolute error, two methods, six paired observations | Primary · compare_trials | Separate metric columns and objective; no composite rank. |
| Evidence / six exact observations | Can I audit the arithmetic? | Original rows plus absolute errors via scope-bound JSON handle | Primary · inspect_artifacts | Unavailable reason; do not invent a file or substitute a resource. |
| Diagnostics / provenance and reproducibility limits | Where did this result come from? | Dataset/protocol, source hash, rules, missing uncertainty | Primary · inspect_diagnostics | Explicit unknown/untested real-world aspects. |
| All views / source evidence | Can I inspect the same supporting record? | Same stable catalog reference + exact handle | Context · inspect_artifacts (primary in Evidence) | Explicit scoped unavailability, never follow a path. |

Acceptance: compare 1.00 (candidate) and 5.00 (raw baseline) µg/m³, with lower-is-better, N=6, same paired holdout, synthetic provenance and no deployment claim; distinguish proposed next step from completed work; open exact records, recalculate both values; find revision and limitations. The declared existing component types carry actual text, units, status and accessible labels; visual reading order, responsive and keyboard behavior are host integration responsibilities and not verified by the SDK check.

## Documentation friction / inferences

- The public starter is sufficient to get a new provider working. Catalog, schema, examples and the installed contract CLI were discoverable and consistent for all intents/models used. No missing capability or private import was necessary.
- The legacy Explorer outer envelopes are described in provider/presentation prose and the starter rather than one dedicated strict outer JSON schema. I used the starter's archived-versus-live behavior, `count` field and recorded status, with the documented empty `alerts` list. The worker requires exact named parameters (no silent resource substitution).
- The native guide specifies a local-key identity and optional expected resource kind, but does not map the legacy display `kind` to native `resource.kind`; the starter uses legacy `Study` and native `trial`. I chose matching semantics here: legacy `Study`, native `study`. The CLI only exposes `--resource-id` and `--view`; the Python check explicitly validates `resource_kind="study"` as documented. Host compatibility for this choice is unverified by the clean-room test.
- For the deliberate null-without-reason mutation the runtime and CLI reject correctly but the error reads “null value requires missing_reason; measured value must not include missing_reason”. It is technically two rules compressed together and would be clearer with only the applicable null case. Unsupported intent and mismatched-resource diagnostics are precise and useful.
- The broad extension checklist includes campaign/run/resume and host/browser checks. This is solely an archived read-only Explorer capability, so a campaign with unrelated methods would defeat the narrow-contract rule. I tested actual legacy/native subprocess calls (including a legacy-only temporary manifest), not a campaign. The host/browser instructions refer to the separate application checkout which was intentionally excluded; browser behavior is not claimed.
- I chose the six synthetic pairs, fixed 5 µg/m³ illustrative correction, lower-is-better paired MAE and descriptive maximum absolute error. No real calibration, uncertainty interval, inference, deployment readiness, or real chronology is implied. The source revision hashes fixture contents, not presenter code or a full reproducibility environment.

## Executed results

From `/tmp/ux-cleanroom-public/author`, with `PYTHONPATH` unset and `PYTHONNOUSERSITE=1`:

- Python interpreter `/tmp/ux-cleanroom-public/venv/bin/python` imported the SDK at `/tmp/ux-cleanroom-public/venv/lib/python3.12/site-packages/researcher/__init__.py` (installed wheel, not checkout).
- Public CLI manifest capability preflight, catalog, semantic schema, semantic fixtures, and all four positive declaration checks passed (exit 0).
- Public CLI rejected unsupported intent at `/sections/0/intent`, mismatched resource at `/resource/id`, and missing value reason at `/models/2` (each exit 2).
- `check.py` completed with **ALL CHECKS PASSED**: discovery/version negotiation; legacy detail/artifact, archive versus live, independent paired arithmetic; legacy-only manifest; all four strict-valid views through actual `Plugin.call` and raw JSON subprocess, repeatability and fixture equality; partial/unknown comparator; three strict-invalid mutations and compiler diagnostics; wrong resource, wrong/unsafe handle and unsupported-view errors.
- No host/application/browser integration or real-world validation was performed.
