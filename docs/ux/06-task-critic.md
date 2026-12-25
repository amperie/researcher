# Stage 6 independent critic B — fresh task simulation

**Disposition:** 86.25/100 on the observed interaction rubric; no dimension below 3, no critical/high task failure reproduced. One moderate heading-order diagnostic and several usability improvements remain. This is a synthetic-browser task pass, **not** independent human usability testing, exhaustive WCAG certification, rollout permission, or verification of external provider infrastructure.

## Method and scope

Used a fresh browser session against the disposable fixture at `http://127.0.0.1:18210/ui` with the current generated UI. I read the rubric (§8.4) and browser setup, not the implementation or acceptance test assertions. Drove exposed controls using Node Playwright and inspected rendered text, screenshots, dialog accessibility snapshots and focused elements. Chromium at 1366×850, then 375×812. The server and browser ran in the same shell:

```sh
UI_TEST_PORT=18210 PYTHONPATH=$PWD /tmp/researcher-p6-clean/bin/python ui/tests/fixture_server.py
# Node Playwright chromium.launch({executablePath:"/tmp/researcher-browser143/chrome-wrapper", headless:true})
```

Timing below captures elapsed task execution including my inspection and REPL dispatch where measured; these are approximate critic timings, not product latency statistics. Selection changes, search inputs and actions are counted; discarded automation locator experiments are not counted as user interactions. No real services, code changes, research launches, or deletions. Saved two draft records in the isolated fixture only.

## Task outcomes

| Task | Actual route and observations | Steps / elapsed | Outcome |
| --- | --- | --- | --- |
| Orient and find the native transit study | Fresh home automatically selected the running assessment; its status and waiting-for-worker reason were immediately legible. Search `transit` narrowed 102 listed runs (80 initially shown) to one. Selected **Transit arrival prediction: held-out comparison**. | Search, select — 2; ~7.2 s including inspection. | Pass |
| Explain result and verify support | Overview: MAE 1.25 minutes vs constant reference 4.00 minutes; lower is better; difference −2.75 minutes, −68.75%; same four held-out observations, arithmetic mean, synthetic protocol. Finding explicitly observed, not deployment evidence; independent real-world validation proposed, not performed. Opened **Open Held-out arrival errors**: four original actual/candidate/baseline triples (10/11/14, 20/18/16, 15/16/20, 12/11/9). Independently computed MAEs (1+2+1+1)/4=1.25 and (4+4+5+3)/4=4.00. | 1 additional opening; ~10.1 s from initial search to verified artifact. | Pass |
| Change provider, historical stage, and compare recorded changes | Closed evidence; search `historical`, chose **Historical weigh station observations** (Provider 1). Overview properly distinguishes 2/3 correct predictions (66.67%) from reference weight, no known unit/direction/baseline/protocol. Open Step 1: 8, explicitly excluded from legacy trend; Changes says no predecessor. Close, Next, Changes shows “Compared with Reference measurement”, Changed · weight, Changed · revision, downloadable snapshots; warns omission is not deletion. | 7 interactions (plus close prior inspector); ~13 s to first-stage changes, <1 s scripted sequence for next-stage changes; ~14 s excluding retries. | Pass |
| Explain blocked execution | Searching `blocked` returned 0 runs; searched known title `Offline dependent` instead and selected. Status says **Prepare / Blocked / prerequisite cancelled: [opaque ID]**. Workflow distinguishes recorded blocked event, pending Publish & review, 0 of 2 recorded; notes denominator is configured stages, not scientific success. | 4 including failed search and Workflow; rough 25 s including locator retries. | Pass with friction |
| Inspect saved record, prepare handoff/seed | Source filter **Saved record** → **signal** → **Record tools**. Objective, recorded 0.96 (not falsely converted to %), no baseline/protocol, repeat proposed. Summary shows related records. Opened Handoff and Proposal seed; editable fields, context snippets, previews and explicit no-launch language. Saved each from the supplied default draft; each displayed saved acknowledgment, exact CLI copy availability, named saved entry and load action. No CLI executed. | 7 interactions from run list, ~14 s to inspect both composer tabs; ~1 s for saves. | Pass |
| Ask archive, open cited evidence | Source **Saved history** → **Archived review linked to saved experiment** → **Ask archive**. Entered question and submitted to synthetic backend. Response: recorded synthetic review measured 0.42 mm, see step 1. Clicked **Loop 1 · Step 1 · Reference evidence**; navigated to exact loop/stage, Evidence view, recorded group. This establishes navigation and citation placement, not authenticity of AI claims. | 6 total; ~11.2 s from archive row to source. | Pass |
| System and destructive-action safety | System → Show diagnostics (one alpha profile, counts including saved handoff and seed) → Scan for orphans (0 Chroma, 0 Neo4j, 1 artifact metadata record, 1 storage object). Review deletion opens consent: “host rescans before deletion,” counts can change, writers must stop, irreversible. Verified **Rescan and delete orphans** disabled before acknowledgment. Cancelled, did not acknowledge or execute. | 4 to confirm; ~5.2 s. | Pass |
| Mobile and keyboard | Resized 375×812; Browse runs opened search/filter drawer, selected transit, drawer closed. Document scrollWidth=375; title wrapped, metric values and supporting evidence remained readable, content scrolled within layout. Keyboard focused evidence reference → Enter opened correctly named dialog with heading focus; Tab reached Close and Download, Escape restored originating button. Desktop tab cycling passes through browser chrome/body and returns to dialog (no underlying app control reached). | 4 mobile interactions; ~0.67 s scripted; 3–5 keystrokes. | Pass |
| Missing evidence and partial source recovery | Search **missing predictions**, select Provider 5 historical record, click Predictions; loading resolved to “The source could not resolve this evidence. It may have been removed or be unavailable on this host.” Retry reattempted and honestly repeated error. Source warning opened to “provider8 unavailable” with Retry workspace; other sources remained usable. Initial loading was visible; zero search results had a clear-filter action. | 3 to missing evidence plus Retry and source disclosure. | Pass |

## Findings

| Severity | Observation and evidence | Recommendation |
| --- | --- | --- |
| Moderate | Broad axe check on selected desktop transit detects one `heading-order` best-practice violation, `<h4>Rationale</h4>` under a level-2 Decision heading. WCAG 2/2.1 A/AA-tagged axe scan separately returned **zero violations** on that page. | Use ordered semantic headings (h3 here), preserve visual token styling; add heading-order check including best practices. |
| Moderate | Transit values and comparison scope are excellent, but at 1366×850, material synthetic-only caveat and actual finding are below viewport; mobile requires further scroll. The first fold says “Better against the stated objective” with insufficient caveat until Finding. | Prioritize concise qualification adjacent to outcome; do not omit the exact sample/protocol or detailed caveat. |
| Moderate | Blocked run clearly states cancelled prerequisite, but opaque ID is the only identification and no direct link to human-named prerequisite appears. `blocked` free text does not search status; status filter offers Needs attention. | Link the dependency when scoped/known, and consider status-search support or more explicit search scope. Don't guess a missing dependency name. |
| Moderate | Some legacy summaries repeat the same status in Finding, with multiple collapsed sections identically titled Supporting evidence; saved record Finding presents raw-ish `Metrics: {'accuracy': 0.96}` and empty Dataset/Detector. Native artifact designated Table opens raw downloadable JSON rather than readable tabular comparison. | Suppress duplicate/empty semantic summaries and distinguish sections; provide accessible table if artifact shape warrants it; retain original JSON in inspector. |
| Low | Handoff preview includes `Best metric: None=None` and `Experiments: None` (captured legacy missing fields); stage controls and links take space even for single-stage archived context. | Use “Not recorded” for missing values, collapse unnecessary controls when only one stage (without removing historical access). |

No blocker or critical/high issue found in these executed flows. In particular, comparisons were not fabricated, missing evidence was explicit, no unacknowledged destructive execution was enabled, and saved drafts did not launch runs. The table preview/qualification and heading improvements are worth addressing before claiming a polished broad rollout.

## Weighted rubric (§8.4)

| Dimension | Weight | Rating (0–4) | Contribution | Observed reason |
| --- | ---: | ---: | ---: | --- |
| Information hierarchy / orientation | 15 | 3 | 11.25 | Immediate title/status/objective, but first-fold native result caveat and initial scrolling cost. |
| Semantic accuracy, trust, evidence | 20 | 4 | 20 | Verified native math from source; explicit unknown comparability/direction and observed vs proposed distinctions; precise link and missing-state behavior. |
| Workflow/task success | 20 | 3 | 15 | All tasks accessible, routine tasks 1–3 interactions from relevant starting view; composer and historical steps more involved, status search and opaque dependency friction. |
| Visual clarity/density | 10 | 3 | 7.5 | Clean hierarchy and table; duplicate sections/raw-ish summaries and extra scrolling. |
| Cross-plugin consistency / extension fitness | 10 | 4 | 10 | Native and two legacy providers use same recognizable shell, comparison/evidence/navigation controls; extension fitness is judged only by visible consistency here, not code audit. |
| Accessibility | 10 | 3 | 7.5 | Named dialog, keyboard entry/exit, focus restoration, WCAG-tagged axe clean for transit; heading-order best-practice violation and limited scope. |
| Responsive behavior | 5 | 4 | 5 | Working drawer, reflow and accessible evidence buttons at tested 375px, no page overflow. |
| State/recovery/accessibility of evidence | 10 | 4 | 10 | Explicit source partial warning/retry, actual evidence resolves, missing artifact retry/report, loading and no results, safe deletion guard. |
| **Total** | **100** | | **86.25** | Meets observed score threshold; no dimension below 3. |

Accessibility test scope: axe in fresh explicit browser context on selected native transit desktop; one best-practice heading violation and zero WCAG-tagged violations. This does **not** establish full-page and all-dialog checks across every fixture, screen-reader operation, contrast inspection in every state, concurrency, stale race, or real backend compatibility. Other automated and independent audit gates remain mandatory.

## Evidence

Ephemeral screenshots taken during the run (local machine paths; not committed runtime artifacts): `/tmp/critic-b-home.png`, `/tmp/critic-b-transit.png`, `/tmp/critic-b-transit-evidence.png`, `/tmp/critic-b-legacy.png`, `/tmp/critic-b-blocked.png`, `/tmp/critic-b-record.png`, `/tmp/critic-b-ask-source.png`, `/tmp/critic-b-system.png`, `/tmp/critic-b-confirmation.png`, `/tmp/critic-b-mobile.png`, `/tmp/critic-b-missing-result.png`. These are synthetic fixture screenshots, not production data.
