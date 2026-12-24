# Final independent dynamic review

Scope: actual Chromium 143.0.7499.0 / Playwright 1.57.0 against the isolated
`ui/tests/fixture_server.py` on port 18211, using
`/tmp/researcher-p6-clean/bin/python`. The fixture uses temporary journals,
mocked Mongo/graph/vector services, actual local provider wire and queue
projections, deterministic archive Ask and temporary filesystem artifacts.
No deployment, external AI call, live provider mutation, or real experiment
was executed. The persisted handoff race used only the disposable fixture;
malformed write and deletion responses were intercepted in the browser.

## Baseline findings, independently reproduced

Existing tests run together before final corrections: **22 passed, 1 failed**
(60 seconds), covering diagnostics (including exact artifact refs, stale
revisions, downloads and modal races), saved editor and System integration,
archive Ask, mobile axe/keyboard and stage-4 navigation.

The failing case was `stage4-shell.spec.ts:95`, "deep link opens a previously
collapsed relationship branch and reveals selected run". At 1200×480, the
selected row existed but remained outside the visible rail. Screenshot,
error context and trace were produced under
`/tmp/final-dynamic-audit-existing/stage4-shell-deep-link-ope-b8c82-ch-and-reveals-selected-run-chromium`.
The desktop CSS had moved scrolling to the run-list element while
`renderLibrary` still managed the outer rail's scrollTop. This is a medium
navigation/reflow issue, not a resource substitution.

Additional direct browser adversarial script (`/tmp/researcher-final-adversarial.cjs`)
produced the following actual results. No pageerror events were reported.

| Severity | Confirmed behavior and reproduction |
|---|---|
| High — persistence integrity | Intercept POST `/handoffs` with HTTP 200 and only a matching source record ID plus saved record ID in both acknowledged summary/list. UI said "Saved handoff. The exact CLI command is ready to copy" although the command was absent, copy disabled and user's title erased. |
| High — pending mutation recoverability | Send a real temporary handoff POST and hold its acknowledgement after successful persistence. Close and Escape were blocked, but browser Back closed the dialog and discarded the pending response without an uncertainty notice. Forward and reopening revealed the saved handoff. This permits an unknowing duplicate attempt. |
| High — destructive-report integrity | After a mocked positive complete scan and explicit checkbox confirmation, intercept a delete response with empty profiles, no errors and positive totals/deleted counts. UI reported "Deletion report received" although no profile verification existed. The delete request itself was intercepted; no deletion performed. |
| Medium — keyboard continuity | With 102 mixed rows, choose All runs, focus Show more runs and press Enter. Row count grew 80→102 but focus became BODY. Searching for the actual last row still found it (one match). |
| Low — Ask citation provenance | Inject a response with a mismatched free-text source title plus one valid coordinate, a duplicate and an out-of-bounds citation. Only the valid coordinate appeared, but the button included the injected title alongside the actual matched stage title. Clicking did select the correct archive/stage, not the bogus title's claimed identity. |

Other adversarial results:
- A scan count represented as a string failed closed and Review deletion
  remained disabled.
- Close an in-flight Ask, reopen, ask again, and deliver the first answer late:
  only the second answer was shown; no stale response contamination.
- Duplicate and out-of-bounds Ask citations were suppressed.
- A saved-record bundle with a mismatched record ID was rejected before
  exposing an editor; Retry remained available.
- Long-list expansion and search beyond initial 80 entries worked.

## Regressions and final verification

The new `ui/tests/final-adversarial.spec.ts` contains separate Back and
Forward pending-write cases using the actual disposable POST, malformed
handoff and proposal-seed acknowledgement cases, malformed/empty-profile
scan and deletion-response cases, late Ask/reopened dialog and citation
bounds, wrong saved-record bundle scope, and keyboard focus after expansion.
The earlier incomplete-scan mock was updated to represent the real
aggregate/profile counts and errors contract.

The host API client now validates saved acknowledgement shape, source
ownership and matching saved-list entry, and scan/deletion profile-level
counts, aggregate counts and errors. The shell guards the active write from
Back/Forward, warns on attempted navigation, and uses the real desktop
scroll container for selected-row reveal. The parent implemented these fixes
while the independent reviewer added regression tests.

Actual command after the fixes (before adding the expansion-focus test):

```sh
npm run build:ui
CHROME_BIN=/tmp/researcher-browser143/chrome-wrapper \
PYTHON=/tmp/researcher-p6-clean/bin/python UI_TEST_PORT=18211 \
npx playwright test --config ui/playwright.config.ts \
  ui/tests/final-adversarial.spec.ts ui/tests/management.spec.ts \
  ui/tests/stage4-shell.spec.ts --reporter=list \
  --output=/tmp/final-dynamic-audit-regression --max-failures=0
```

**25 passed, 44.5 s:** seven new cases, six management cases, and all twelve
stage-4 shell cases including the previously failing deep-link selection
reveal. The intercepted malformed saves retain title and form edits, block
retry and copy pending verification, and no longer claim to have saved.
Both attempted Back and Forward preserve the active exact scope, retain
the in-flight acknowledgement, and resolve to one persisted handoff in
each test. Malformed storage reports do not authorize or confirm deletion.
The genuine disposable scan-confirm-delete integration still passes.

The browser's page-leave confirmation and session warning for actual
document unload are additional shell safeguards, not separately exercised
in this particular regression set. The direct Ask free-text title behavior
is a low-severity source labeling concern; stage identity is still held to
the exact matched coordinate. No universal external-plugin or real backend
compatibility claim follows from these disposable integration results.

After the expansion-focus correction, the targeted `--grep 'long list expansion|desktop exact link'`
run against `final-adversarial.spec.ts` and `acceptance.spec.ts` passed
**2/2 in 11.4 s**. Keyboard activation now focuses a newly revealed run
inside the viewport, and the desktop deep link keeps search visible while
revealing an item beyond the first list segment.

### Late malformed-list response probe

A final independently intercepted real workspace listing (96 genuine rows)
added a single row using unsupported `source: "bogus"`, leaving its other
basic identity fields populated. The archive detail loaded, but the library
remained at three previously merged healthy rows and freshness remained
"Loading sources…" after waiting 8.5 seconds; the workspace response had
returned. No pageerror was surfaced. The client accepted arrays without
verifying nested row shape, allowing an unsupported source label to break the
merge and hiding the recovery path. This was a **high malformed-host-response
resilience defect**, distinct from a real provider wire failure (the fixture
adapter normally normalizes provider rows before returning them).

The client now quarantines invalid source/type/scope rows and malformed
nested trials, reserves healthy root IDs before checking child identity,
preserves valid parent and independent rows, and reports an explicit source
warning. The browser regression uses exactly the malformed host listing and
a malformed nested trial and checks that healthy provider and archive rows
remain searchable, both invalid entries are absent, and the warning appears.

Final targeted rerun after listing quarantine: **14/14 passed in 40.7 s**
(`final-adversarial.spec.ts` and `acceptance.spec.ts`, same isolated browser
and server; logs at `/tmp/final-dynamic-audit-listing.log`). This includes all
nine new adversarial regressions and all five task/lifecycle/long-list
acceptance cases. TypeScript build and `npm run check:ui` also passed after
the correction. No critical/high defects from these independently reproduced
cases remain unaddressed in the targeted verified build.
