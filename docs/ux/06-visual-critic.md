# Final visual/heuristic critic A

Independent fixture-browser inspection, not human usability research or accessibility certification. Scope: actual built semantic preview and original workspace, deterministic disposable local fixtures; no real services, writes, jobs, provider mutation, or deployment. This is a visual/heuristic pass, not a substitute for independent task simulation B, compatibility, extension, full test, or release gates.

## Method and observed execution

Read the normative rubric in [UX engineering §8.4](../ux-engineering.md). Used the existing installed Playwright/Chromium and axe-core, on the actual ASGI app with fixture routes, not screenshots rendered from an unrelated mock or the source alone. Started fixture server and browser in the same disposable shell with cleanup; no changed production/test files. The local inspection scripts and raw screenshots/DOM/axe results are under `/tmp/critvis06/` (temporary, not committed). Reproduction from repository root:

```bash
UI_TEST_PORT=18207 PYTHONPATH="$PWD" /tmp/researcher-p6-clean/bin/python ui/tests/fixture_server.py >/tmp/critvis06/server.log 2>&1 &
srv=$!; trap 'kill $srv 2>/dev/null || true' EXIT
for i in $(seq 1 80); do curl -sf http://127.0.0.1:18207/ >/dev/null && break; sleep 0.5; done
node /tmp/critvis06/inspect.cjs
# separately, restart the fixture server as above for each independent inspection:
node /tmp/critvis06/supplement.cjs
node /tmp/critvis06/extra.cjs
```

Browser executable `/tmp/researcher-browser143/chrome-wrapper`. Inspection scripts used `chromium.launch`, a context/page, reduced motion, actual role/name queries, readiness (title, main aria-busy, source freshness), viewport screenshots, document scroll width and `AxeBuilder.withTags(['wcag2a','wcag2aa','wcag21a','wcag21aa'])`. First harness attempt stopped at axe because it used browser.newPage instead of explicit context (fixed; no product result inferred). Second stopped after successful outcome/gallery/partial/Ask captures due to a strictly ambiguous regex selector for worker name plus JSON preview; supplement used exact worker name and completed. Supplement/extra each exited 0, no pageerror events logged. The legacy landing view was also recaptured after source loading settled.

### Actual screenshot inspection

| Screenshot (temporary path prefix `/tmp/critvis06/`) | Result |
| --- | --- |
| `outcome-{1440,1024,768,390,320}.png` | Clear title, recorded metadata, 1.25 minutes vs 4.00 minutes, difference -2.75 minutes, lower is better, -68.75% of positive baseline. 1440/768 include scoped details and evidence; smaller heights require vertical scrolling. At 320, values still sit side by side legibly and controls wrap. |
| `browse-320.png`, `search-recovered.png` | Mobile browse switches to dedicated run list, labeled search, source/status filters, campaign tree/all runs and attention count; desktop search can recover from deep list scroll by focusing it. |
| `gallery.png`, `gallery-sections-{3,6,9,12,15}.png` | 18 model instances actually rendered. Status/observed interpretation/limitations before generic details. Trial table and scope, decision explicitly proposed, progress 2/3 with verification pending, stage/relationship availability qualifiers, missing matrix cell “Not recorded,” disabled form and reason. |
| `partial.png`, `root-fallback.png`, `empty.png` | Invalid section gets prominent warning and disclosure; valid sibling finding survives. Unsupported root transparently falls back to original saved evidence. Empty saved history explicitly says no stages recorded, disables Changes/State. |
| `historical-provider.png`, `legacy-settled.png` | No new native capability required for historical provider: ratio 2/3 (66.67%), unit/direction/baseline not recorded, comparability not established, bounded linked review disclaimer. Original `/` still renders archived view, workflow, warning and related external evidence. |
| `evidence-dialog.png`, `evidence-ready.png`, `primary-evidence-ready.png` | Loading visibly distinguished from source content; keyboard Enter opens selected artifact, Escape restores exact gallery trigger; ready preview provides scoped run name, exact JSON and download. Primary four observations agree with metric (candidate absolute errors 1,2,1,1; baseline 4,4,5,3). |
| `ask-mobile.png` | 390px dialog has title, source, prompt verification instruction, labeled Question, clear submit and close. Enter opens, Escape restores Ask archive trigger. |
| `record-dialog.png`, `record-mobile.png` | Summary key/value fields distinguish unknowns; details collapsed, tab-like actions. At 320, tabs wrap rather than clip, proposal draft labels and editable template shown; dialog scrollWidth/clientWidth 306/306. Opened read/draft view only, no persistence. |
| `system-dialog.png`, `system-mobile.png` | Worker state separated from diagnostics and orphan maintenance. “No worker is started or modified here”; no scan, Review deletion actually disabled. At 320 modal scrolls vertically, title/close visible. Did not run deletion. |

The viewport document scrollWidth equaled width (1440, 1024, 768, 390, 320 respectively). Preview overview all five widths, mobile browse, gallery, evidence loading/ready, partial, fallback/empty, historical-provider preview, Ask mobile, record desktop/mobile and system desktop/mobile had **zero axe WCAG 2/2.1 A/AA violations** in these snapshots. Legacy `/` is a compatibility visual spot-check, not included in axe for this particular critic. Focus indicators are visible and opening/closing evidence/Ask by keyboard worked. Mobile header, navigation buttons and principal dialog controls measure 44px high; desktop targets generally 36–44px. Narrow viewport is a reflow spot-check, not a physical touch/assistive device or browser zoom certification. Did not exhaustively test Tab traversal, alternate engines, injected stale/error races, mutation, or every chart/record tab in this critic; those remain separate functional/automated gate responsibilities.

## Findings

**Medium – desktop browse filters scrolled far out of view on direct link.** At 1440 and 1024 with 102 mixed runs, list auto-scroll positions selected primary near bottom and search/source filters disappear above the viewport; one row's top is clipped by header (outcome screenshots). Actual `Find a run` bounds at 1440 on a fresh primary route: x 16, y -6003.58, width 267, height 42. Focusing the correctly named search moves it to y 145.42 and restores the entire filter area. This costs a discoverability/scroll interaction but does not block selection, focus, filtering or evidence. Prefer a sticky search/filter area above the independently scrolling results, or a persistent browse/search affordance when scrolled. Regression should verify direct deep link with 80+ rows keeps search and selected row navigable. Mobile dedicated browse does not exhibit this initial-scroll issue.

**Low – duplicate partial state messaging adds density.** The malformed optional fixture shows top amber warning, card Partial badge and repeated same sentence, nested unavailable-section disclosure and distinct evaluation Partial status. Semantic envelope and evaluation states are separate and should stay distinguishable, but copy/presentation could combine the repeated envelope sentence and make the difference explicit. Do not remove localized details or incomplete evaluation state.

**Low – tools precede scientific outcome on narrow screens.** At 390 and 320 the open Run tools disclosure wraps Copy link onto extra line and pushes scope/findings below first viewport. Main comparison and direction remain visible. Consider default collapsed tools on compact layout while preserving quick access and discoverability. JSON preview is intentionally on demand; no need to display raw payload in primary outcome.

**Low – formatting density.** Legacy and native time displays use mixed readable date vs ISO UTC strings within sections. The extra “Recorded: 4” beneath baseline 4.00 minutes adds little at first view. These do not misrepresent data, but standardize visual date format (retain exact UTC in provenance) and avoid redundant repeats where not needed.

No critical/high visual, semantic-trust, or accessibility defect observed in this scoped inspection. The desktop clipped row is an independent scrolling/pinning issue rather than horizontal overflow across viewport breakpoints. It is not a reason to claim perfection. No change to production or tests made by this critic.

## Weighted score (§8.4)

| Dimension | Weight | Score 0–4 | Weighted | Concrete reason |
| --- | ---: | ---: | ---: | --- |
| Information hierarchy and orientation | 15 | 3 | 11.25 | Purpose and outcome apparent immediately once selected; desktop browse filters can be offscreen; compact tools compete with outcome. |
| Semantic accuracy, trust and evidence | 20 | 4 | 20 | Correct primary metrics verified against four actual shown observations; justifications/limits, legacy unknowns, explicit missing matrix entries, proposed vs recorded status. |
| Workflow/task success | 20 | 3 | 15 | Evidence, system, record each reachable from selected view with one button; Ask one disclosed button, mobile browse one button. Evidence open/close verified; direct-link browse friction and task breadth reserved for critic B. |
| Visual clarity/density | 10 | 3 | 7.5 | Clear consistent typography, border/space sections and values. Partial warning and Raw recorded baseline duplicate; tools occupy narrow fold. |
| Cross-plugin consistency/extension fitness | 10 | 4 | 10 | Primary native, full catalog, partial/bad root, historical and archive previews share typed sections and navigation; no per-domain visual grammar evident. Extension authoring fitness itself belongs to compatibility/code gate. |
| Accessibility | 10 | 3 | 7.5 | Zero tested axe violations, visible focus, keyboard evidence/Ask recovery observed, labelled controls; no manual assistive tech/participant verification and no exhaustive focus pass here. |
| Responsive behavior | 5 | 4 | 5 | Five required viewport widths fit; 320 two-up metric, wrapping controls, mobile browse/dialog usable; within-dialog vertical scroll. |
| State/recovery/accessibility of evidence | 10 | 4 | 10 | Explicit source failure, localized partial, incompatible root fallback, empty, loading, scoped ready evidence, original evidence access; destructive action disabled before scan. |
| **Total** | **100** | | **86.25** | Threshold 85, no score below 3. |

This visual rubric passes numerically on the observed fixture scope. It does not independently discharge unexecuted mandatory checks (e.g. stale races, task simulation, mutation safety, physical accessibility testing), certify actual users or real deployments, or authorize migration of `/`. Retain explicit opt-in and any independently identified release blockers.
