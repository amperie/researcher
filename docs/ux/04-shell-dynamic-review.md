# Stages 3–4: independent dynamic shell review

Review scope: real rendered semantic workspace served by the existing app with
disposable archive/history/journal/queue, actual provider subprocess wire, and
synthetic record/artifact services. No production data, external plugin code,
network deployment, or research execution was used. Chromium 143.0.7499.0 and
Playwright 1.57.0. Existing `/` and legacy routes were not changed.

## Adversarial sweep: failures reproduced, then repaired

The six targeted browser tests initially **all failed** against the committed
preview. They all passed after fixes.

| Severity | Confirmed defect | Correction and regression |
|---|---|---|
| High (accessibility/workflow) | Keyboard skip link rewrote the scoped hash to `#ui-main`, clearing the run. | Prevent the hash mutation, focus the main region; assert the exact selected title and hash survive. |
| High (recoverability) | Temporary workspace list failure permanently discarded the legacy deep-link target. | Retain the pending route and resolve it after a successful retry. Do not silently substitute another origin while the higher-priority workspace lookup failed. |
| Medium (historical evidence continuity) | Retrying a failed detail load discarded the requested state/changes pane. | Carry the pane through explicit retries, recover the state dialog and validate the original recorded value. |
| Medium (incorrect status) | An identical, successful detail refresh retained a stale failure notice. | Track stale detail status separately and clear it on successful recovery without replacing unchanged presentation content. |
| High (scientific evidence identity) | Malformed explicit loop selection, e.g. `loop=-1`, was treated as omitted and silently displayed another stage. | Reject invalid/duplicate selection parameters and ambiguous scope parameters; test no unrelated stage renders. |
| Medium (misleading navigation) | Clearing a resource route left stale metadata and a legacy link pointing to the previous run. | Reset header metadata, notices, related-run region, old pane and legacy target while the selected resource is unavailable. |

The follow-up implementation also preserves the evidence/diagnostics tab when
changing stage, can select a loop with no recorded steps without substituting an
earlier loop, and disables temporal State/Changes actions on synthetic saved
record sections. Clearing a profile filter restores metric options. Live
workspace polling removes departed healthy-queue jobs despite unrelated
provider failures. Direct scoped links expand a selected row's collapsed
ancestors and scroll the sidebar once, without repeatedly scrolling on polling.
A large list includes the selected row beyond the initial display cap when
unfiltered. A name-spaced legacy provider hash cannot resolve an archive with
a coincidentally identical ID.

A separate task-agent browser test found the global System dialog could close
when the initial automatic run selection completed. The initial non-interactive
selection now preserves an already-open global dialog; explicit navigation
still closes obsolete resource dialogs. Its verification is reported with the
management suite, not counted among the 12 shell cases below.

## Stage 4 parity work

- Existing explicit external archive/review, parent campaign, provider-local
  links, campaign and saved-record family relationships map into checked scoped
  links. They never infer lineage by title. External results are labeled as
  measured outside the workflow; a review link does not establish which code
  executed. Namespace-colliding provider IDs cannot silently become each
  other's links. The old provider wire/metadata is unchanged.
- Additive host `record_links` contains bounded candidate scopes from the
  stored detail's explicit `profile` and `record_ids`. The shell additionally
  requires an independent list entry with exact scope ID/profile/key and not
  read-only before exposing linked inspection. A candidate is not authority
  to write a record. Invalid keys are omitted and missing records are not
  selected. Direct record scopes have the dedicated inspector. Linked
  inspection navigates to the record's exact scoped URL first.
- Shell exposes shared System, record and archive Ask controllers; archived
  citation actions open the exact stage's evidence. Original UI remains the
  default, with scoped legacy fallback and intact backend handlers.
- The deterministic provider fixture now explicitly links a historical
  measurement to a stored review; the disposable archive fixture includes
  explicit IDs of an actual temporary saved record, a missing record, and an
  invalid record identifier. No special-case provider UI was introduced.

## Actual commands/results

Run from the checkout root with the graph/test Python environment and local
Chromium selected:

```sh
npm run build:ui
CHROME_BIN=/tmp/researcher-browser143/chrome-wrapper \
PYTHON=/tmp/researcher-p6-clean/bin/python UI_TEST_PORT=18201 \
npx playwright test --config ui/playwright.config.ts ui/tests/stage4-shell.spec.ts \
  --reporter=list --output=/tmp/ux-stage4-shell-final --max-failures=0
```

- Baseline targeted cases before fixes: **6 failed** (actual screenshot/trace
  evidence in temporary output `/tmp/ux-stage4-dynamic-before`).
- After initial repairs: **6 passed**, 13.4 s.
- Combined intermediate original shell + new cases: **13 passed, one failed**
  because the test's metric option text locator was wrong; the failure snapshot
  visibly contained the exact accuracy option. The locator was corrected.
- Latest stage-4 targeted cases: **12 passed**, 26.3 s. Tests cover the six
  reproduced regressions plus external review round trip, collapsed selection
  reveal, metric-filter reset, exact saved-record inspection, stage evidence
  context retention, and queue polling with an unrelated source failure.
- Original existing shell suite: **4 passed** in the combined intermediate run.

## Caveats

This sweep establishes behavior against the disposable integration fixture and
the adversarial cases above, not universal real-plugin compatibility. Exact
legacy links cannot safely infer a missing external relation, and legacy
concatenated keys may inherently be ambiguous; prefer explicit scoped links.
A failed workspace list intentionally leaves an unresolved legacy deep link
pending instead of routing a same-name archive in its place. A new explicitly
scoped archive link remains usable independently. Record edits/maintenance
and Ask endpoint semantics are validated in the separate management sweep.
Full end-to-end integration, coverage, visual, accessibility, independent
usability and extension-author gates must use their own actual results.
