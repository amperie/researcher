# Stage 1 — Product design, information architecture and responsive interaction specification

**Status: approved for additive opt-in implementation by two independent design reviewers; no default switch approved.** Reconciled to Stage 0 inventory (`bfd8632`, docs/ux/00-static-inventory.md and 00-dynamic-baseline.md): current environment had no configured deployed providers; fresh suite 583 passed, 83.37% coverage, original smoke + 14 synthetic fixture scenarios passed, all old UI. No new design implementation metrics are claimed. Source checkout observed at `3fa8900` (compatibility-staged final local work); sources: `docs/ux-engineering.md` §§2–9, `web/README.md`, `docs/getting-started.md`, `docs/extensibility/presentation.md`, `docs/refactor/09-final-validation.md`, and current `web/static/{index.html,workspace.js,records.js,workspace.css,records.css}`, `web/{app.py,progress.py,service.py}`, `navigator/routes.py`. Inspected prior actual browser audit screenshots `/tmp/p9-audit-package/screenshots/{desktop-rainfall,mobile-soil-320,desktop-history}.png`. Those are **prior** synthetic-fixture screenshots, not proof of the future UI. All numbers/wireframes below are illustrative synthetic examples unless called observed. No live provider inventory/real record access is asserted.

## 1. Product brief

**Primary outcome:** a researcher can locate the relevant run, correctly interpret available outcome/evidence against the question and controls, and choose a warranted next action without having to decode raw state or storage internals.

Users are roles, not separate auth identities: (1) scientific researcher reviewing findings, hypotheses, comparison and follow-up; (2) experiment operator monitoring queue, worker and failure/prerequisite; (3) reviewer/reproducer checking provenance, exact snapshots, artifacts, lineage, protocol, missing evidence; (4) maintenance operator checking system/source health and carefully repairing orphan projections; (5) AI extension author supplying factual semantics and supported capabilities, not writing frontend code. Optimize for the first three; don't put admin or plugin implementation in the scientific flow.

Observed audit issues: rain gauge evaluation showed generic saved-events/loops/metric-count cards plus seven no-evidence phase boxes before actual values at desktop 900 px high; soil long title at 320 px naturally wraps but a separate stage card, duplicated title, narrow row table and tiny controls delay outcome; history repeats record/phase identity and displays alerts separately even when healthy source selected. Audit also found raw-heavy diagnostics and generic alerts. These are information hierarchy failures, not a request to conceal history. Existing evidence/prediction preview, links, saved records, state exports, workflow lineage, action confirmation and provider scoping are useful. Preserve all.

### Task and risk matrix (proposed targets, measure in Stage 0 and Stage 5)

| Actor/task; starting view | Desired completion / test data | Interactions target | Cost of getting it wrong |
|---|---|---:|---|
| Researcher opens selected campaign or run | Within ~5 seconds identify objective, observed status, and latest outcome or why unknown; distinguish external review from execution | 0 from selected view | Wrong conclusion/effect attribution |
| Compare a trial to control or another trial | Explain direction, unit, denominator, cohort, numerical difference, sample/uncertainty caveat, and comparability. No ranking of heterogeneous metrics | 1 from overview; ≤2 with selection | False winner, wasted GPU/time |
| Evidence reviewer audits finding | Open actual linked held-out predictions or ordinary artifact, inspect missing values/error, download, close and return to same trial/filter | 1–3 | Unsupported claim, loss of reproducibility |
| Operator identifies blocked/failed/running work | From library needs-attention filter locate first blocking stage/reason and freshness; distinguish queued/pending/unverified updates, not just step count | 2–3 | Incorrect rerun, duplicate effect, false success |
| Researcher reviews director recommendation | Understand recorded versus proposed, reason, prerequisites and no auto execution; where available draft a handoff/seed, preview, save/copy exact CLI | ≤2 to form; save deliberate | Accidental new workload, stale CLI |
| Reviewer traces older run | Open family/linked campaign, timeline/loop/step, compare before/after, inspect snapshot/exact values/export; differentiate plan, snapshot, record sections, archive | ≤3 to relevant mode; advanced steps allowed | Falsely reconstruct missing transitions |
| Cross-source search | Filter/list, switch providers even when raw IDs equal, return via browser history/deep link; exact original title remains available | ≤3 from browse | Mixing unrelated trial data and artifacts |
| System maintainer | Inspect worker/source health, diagnostics and completeness, scan orphan candidates, understand uncertainty, confirm only authorized supported deletion after writers stopped | Explicit multi-step, no one-click delete | Irreversible evidence loss |
| AI presenter author | From public schema/catalog, add another domain's comparable/unknown metrics and evidence with no core frontend edits; unsupported shape localized fallback | Offline validate then fixture run | Unbounded bespoke UI, failures breaking other sources |

Task time/steps are design targets; do not claim successful measured usability. Test knowledge accuracy, not simply successful clicks. No tasks require launching experiments, direct DB mutation or changing network configuration; retain existing operation confirmations. Brainstorm session API exists but the current HTML/JS does not expose controls (confirmed by Stage 0). Preserve API; do not add a new UI by assumption. **Do not create a new costly launch workflow** solely to expose latent endpoints.

## 2. Proposed navigation and hierarchy

One searchable **Runs** library, same grouping as existing Campaign tree / All Runs, with campaign/trial/standalone/execution/history/record labels expressed as human entities, scope/status as supporting descriptors. Preserve linked external evidence and review with explicit relation labels; retain unlinked records and read-only Unassigned records. System is an independent destination/dialog, not another tab on every run. No provider-specific global navigation.

Selection route:
- Existing canonical `/#run=<opaque-existing-ID>&loop=0&step=0&view=evidence|changes|state|files` continues to open exactly associated run/loop/stage/view. Do not rekey IDs, primary names, or secondary namespace `providerN~local` (existing positional prefix remains stable only with manifest order unchanged); do not map bare collisions to another provider. Legacy routes/REST still work. Existing record, history and artifact resolution retained. New internal slot selection is additive, e.g. `panel=workflow|comparison|record|...`; absent panel with explicit legacy view/step resolves prior intent; no reinterpretation of copied links. Confirm query/hash precedence and browser history against Stage 0.
- **Overview** (default when no explicit stage/view is linked) surfaces task-oriented current conclusion, status, metric comparison (when valid), material caveat, meaningful evidence, intervention and relevant links. Clicking trial/step selects the exact entity, not a broad campaign substitute.
- **Workflow** preserves loop selector, observed sequence, phase grouping, repeated visits, configured queue pending stages and director transitions/reasons; archive events and saved-record sections not falsely plotted as execution. Selecting any stage opens same outcome + secondary Changes, State, Artifacts. Compare and lineage are contextual; keep tabs/nav labels consistent across kinds; omit an irrelevant slot with explicit explanation where necessary rather than seven disabled placeholders.
- **Compare** if data exists (single comparison component may live inline in Overview; no duplicated full table): exact values, valid scope and baseline, directional objective, uncertainty and qualification, table accessible by default. Trend only independently comparable ordered series; otherwise labeled trial table. Existing legacy trend access remains in saved evidence/fallback where semantics cannot be enriched.
- **Evidence** shows data/type/source availability and references; detail opens modal/sheet with existing preview/download, then focus/scroll restores. **Records and lineage** exposes saved-record summary, relationship graph and table, family, handoff/seed and original JSON; never promote them to mandatory workflow or conflate draft and stored record. Diagnostics always available on demand. Duplicate summaries (e.g. runTitle already shown) removed from primary view.
- Primary view action based on job: Explore result or linked evidence on completed run, inspect failure/reason on blocked run, inspect workflow on in-progress no result. If no justified consequence, no primary action. Save is primary only inside editable handoff/seed form. Refresh, share/copy link, secondary actions consistent and accessible; don't add Cancel, Retry/Run unless an existing exposed authorized handler and state can be verified.
- Browser Back and Forward across explicit resource/slot/loop/stage navigation (push history for deliberate navigation; replace for polling only). Preserve filters, expanded branches, scroll/selection, open artifact trigger and draft inputs per resource; no accidental auto-follow after manual stage selection. Offer explicit Follow latest toggle or equivalent existing follow behavior. New response invalidated by selected scoped resource + request/revision; preserve stale last known with freshness and source reason, never present another source as selected. All source problems visible in compact shell status summary; expand specifics, promote selected source affected to inline failure. Search loading doesn't clear healthy rows.

## 3. Information architecture worksheets

Stable view IDs below are **design intentions**, not newly published contract names. Compiler owns ordering and semantic component selection; adapters only provide valid typed facts. Every row specifies datum → question → source → transformation → priority/component/disclosure → missing behavior. E=essential/default, C=context/default unless indicated, A=advanced/on demand, D=diagnostic/on demand. Data stays in original evidence if not displayed. Avoid sending arbitrary raw data to renderer. All view state scoped by existing provider/resource and stable subresource ID; request freshness tracked separately from scientific result status.

### A. `runs.library` — browse/search/filter, all resource kinds

Researcher/operator: What should I inspect? Primary action select matching run. Entry via root/Runs, exit selected overview/back preserved. Acceptance: find namespaced duplicate IDs via full label/profile/source; filter needs attention; retain selected resource and matching tree ancestors, browse older/unlinked items, share deep link. Mobile dedicated list page/sheet with Back; keyboard native search, labeled selects, tree disclosures (not custom ARIA tree unless full key contract), selected state and result counts announced.

| Datum | User question | Source & transform | Priority / semantic intent | Disclosure & missing |
|---|---|---|---|---|
| Title, kind, profile/domain, source/scope, status, last observed | Which run? Why now? | `/workspace/runs`, `/runs`, `/api/runs`; dedupe only valid scoped identity; preserve title; map known status labels | E resource_list/status | Default; missing title fallback "Untitled run" + ID advanced; unknown date/status explicit |
| Campaign parent, family, trials, links/roles, coverage | Belongs where? Measured or reviewed? | existing row `parent,campaign_ids,links,external,trials,coverage,family_key`; retain actual references, no speculative lineage | C resource_list, optional expanded branches | No verified parent → standalone/unlinked; external role distinct; missing coverage historical |
| Search, state/source/profile/campaign/machine/year/multi-loop/min-max metric | Narrow to relevant resource | existing filters; show currently valid options; exact value range scope; don't combine metrics across units or silently drop records | E search + state/source; A other filters | Default search; details; clear all; no matches vs unavailable source distinct; ambiguous metric range retain legacy explicit caveat |
| Pagination/loading, result count, source alerts | Is list complete? | existing bounded API/list cap; label counts shown/known not total if unknown; preserve old source ordering where contract required | C status/resource_list | Load more; partial source alert; no false empty complete |
| Raw IDs, exact timestamps, original kinds | Verify identity | original scoped key and source; copy/share | D diagnostics | On demand; never infer missing |
 
### B. `campaign.overview` / `run.overview` — orient and decide, campaign, study, archive, plan, record, execution

Researcher: What is being tested, learned, uncertain, next? Primary action inspect actual linked outcome/evidence (or intervention when needed). Entry library or exact link; related results linked by scoped ref with back; open selected loop/trial in Compare/Workflow. Acceptance: full run vs planning-only or external-review unambiguously labeled; successful process not evidence of supported hypothesis.

| Datum | User question | Source & transform | Priority/intent | Missing behavior |
|---|---|---|---|---|
| Objective/direction, title, supported source and coverage label | What and which study? | detail.title, saved direction/profile/summary, `coverage`; full title, native objective where provided | E understand_objective | "Objective not recorded"; generic title not generated objective |
| Lifecycle, observed last stage/updated, incomplete/blocked reason | Where now? | authoritative run/job/stage status and pipeline_outcome; source timestamp; status separate from evidence validity | E monitor_health/intervention | recorded/unknown, unavailable not succeeded |
| Measured result and hypotheses, assessment, evaluation summary | What did we learn? | native finding or actual saved summaries/results/metrics; attribute interpretation (AI/user/measured); preserve original qualifications | E understand_finding/evaluate_hypothesis | "No verified outcome recorded"; no generated conclusion, zero not missing |
| Primary metric + same protocol baseline, direction and scope | Better? Compared to what? | canonical evaluation/comparison or native valid semantics; legacy hints preserve literal display; unit and provenance | E compare_outcomes | Values alone when comparability/direction unknown; no ranking/trend inference |
| Next step/director recorded decision and rationale | What should happen? | saved decision fields; linked next_step records; explicit proposed vs executed/recorded | C understand_decision | "No decision recorded"; no action manufactured |
| External measurements, parent/review link, family | Which research produced/reviewed this? | scoped existing `links/external/owner` | C evidence_list/resource_list | no verified link; never claim generated code executed |
| Known checked stages/total and freshness | Work remaining? | only job/configured meaningful denominator or known actual progress | C monitor_progress | indeterminate; avoid count cards unless user asks counts |
| Loop, event/record counts, all original saved event summaries | What is the extent of history? | actual loops/steps; secondary workflow | A timeline | loop count only if known; one event not one complete workflow |
| Exact revision, manifest, raw metadata/config | Can I reproduce? | saved checkpoint/repro or canonical refs; preserve original | D diagnostics/evidence_list | legacy unknown/incomplete not false verified |

### C. `trial.comparison` / `step.outcome` — measured outcomes or stage-level evidence

Researcher/reviewer: What actually happened on this trial and how does it compare? Entry chosen trial/stage, overview compare, links. Primary action inspect supporting artifact or relevant reason. Next/previous event, loop selector and selected stage stable. Acceptance: loss minimized, accuracy maximized, ratio formatted once, denominator exposed, tie/zero/negative/unknown handled, failed trial excluded from scientific winner but raw outcome retained.

| Datum | User question | Source & transform | Priority/intent | Missing behavior |
|---|---|---|---|---|
| Selected stage/trial title, source lifecycle, actual observed summary/time | Which evidence? | `detail.loops[].steps[]`; stable ref; distinguish queue state/log vs snapshot/record | E objective/status/finding | no outcome saved, pending/unavailable explicit |
| Metrics exact values, label/unit/format, objective, baseline | How did it perform? | existing `metrics,total,presentation.columns,title,guide,unit,format`; native model/canonical result authoritative; retain exact raw value separate from rounded text | E metric_comparison/comparison_table | null N/A reason; finite values incl zero; unknown direction no winner; legacy guide is prose not validated objective |
| Protocol, dataset/split, scope/sample size, aggregation, uncertainty | Comparable and trustworthy? | domain declared or saved canonical facts only | E when limits/change winner; C otherwise | unknown reason; cross-unit/split comparisons disabled; no invented significance |
| Stable series/trend flags and ordered iteration/time axis | How evolved across same trials? | `presentation.columns.series`, trend exclusions; native series if order & comparable; explicit legacy saved trial values with no unverified trend claim | C observe_trend or sortable comparison_table | one point not trend; gap, no ranking unknown; retain legacy raw links |
| Metric/evidence link, attached source/time/availability | Verify measurement | `files.handle`, column.file/name match, inline values, groups/output; scoped ref | C inspect_evidence/inspect_artifacts | unsupported/missing handle distinct from empty list; no artifact fabricated |
| Director decision/AI interpretation, worker logs provisional | Was a recommendation or result observed? | `output.decision/director_decision,state.director_decision,progress_log,events` | E if failure/current; C status/decision | "Awaiting verification"; unknown denominator indeterminate |
| History exact rows, filters, all state groups output/settings | Need original measure/configuration? | current detail/filter/legacy sections | A/D diagnostics | no capture → explicit; not zero; export originals preserved |

### D. `run.workflow` / `stage.timeline` — recorded workflow, attempt and path

Operator/reviewer: What was attempted, completed, planned, skipped or failed? Entry overview Workflow or explicit legacy stage link; select step opens outcome/changes/state/artifacts. Preserve loop (selected title, previous/next), follow latest, keyboard. Acceptance: history gaps not inferred, repeated visits represented, blocked prerequisite reason visible, configured pending queue stages distinguished, progress denominator only if known.

| Datum | User question | Source & transform | Priority/intent | Missing behavior |
|---|---|---|---|---|
| Stage names, outcomes, attempt/loop, dates | What actually ran? | `loops/steps`, events, snapshots; ordered by saved evidence | E timeline/status | unknown phase/Other evidence; no stage insertion as completed |
| Configured phases/queue stages and known pending | What remains? | actual job/configured pipeline; legacy phase mapping alone is categorization | C timeline/progress | unknown plan; no empty placeholder forest, collapsed coverage text |
| Observed transition edges, director choices, branch/retry | Why this path? | saved transitions/trace/decision; distinguish proposed/recorded | C timeline/decision/graph with list alternative | gaps labeled; no inferred arrows between separate runs |
| Blocked/failed reason, active host, attempt, priority, prior evidence, worker update | Intervention? | execution `job,request,state.events,blocked_reason,host,device,worker,attempts,priority,progress_log` | E status/intervention; C progress | not assigned/unavailable/stale; live provisional not verified |
| Full event positions/date/source, phase groups, original payload | Trace exact state | timeline disclosure/diagnostics | A/D | recorded only; no fabricated missing timestamps |

### E. `stage.changes` and `stage.state` — exact evidence inspector

Reviewer: What changed, what fields were actually captured? Entry selected stage, tabs/links; back exact stage. Primary action download state when available, not edit. Acceptance: show Added / Changed / Not captured with before/after; first stage explicit; distinguish queue event reconstruction from scientific checkpoint; original JSON retained exactly, no mandatory raw reading.

| Datum | Question | Source & transform | Priority/intent | Missing |
|---|---|---|---|---|
| Before/after stage and scope, snapshot completeness/provenance | Compared with what? | existing preceding step/loop; state vs groups, source labels | E finding/status | first saved step or no comparable capture; omissions not deletion |
| Changed field label, prior/current exact values | What changed? | original state keys/values; compare deterministic typed values | E resource_list/diagnostics with expandable fields | absent distinct from null; no change only if truly comparable |
| Snapshot source, safe state, job current settings | What was known? | state snapshot, reconstructed event, recorded groups or request | E source explanation then C field list | "No state snapshot saved"/incomplete, not empty success |
| Manifest, repro fields, old/new raw JSON, code/log/config, state export | Reproduce and debug | authoritative captured payload and established safe export | D diagnostics; native JSON/plain text download | unavailable reason; never synthesize paths/hash |
 
### F. `evidence.artifacts` + `artifact.preview` — open supporting evidence

Reviewer: Is the cited artifact available, and what does it contain? Entry metric/finding link or stage/tab; keep filtered list and focus on return. Primary action Open artifact; inside preview Download (existing supported representations). Use modal at wide, dialog sheet/full at narrow, Escape/Close/focus trap and restore; accessible name, no rendering raw markup. Acceptance: exact selected scope; ordinary JSON, predictions incorrect-only, original authorized link, missing/slow/404 explicit, export retained.

| Datum | Question | Source & transform | Priority/intent | Missing |
|---|---|---|---|---|
| Label/type/description and provenance, availability | Which support? | step.files, groups, output, state.events, record backend artifacts; distinct inline values vs handle | E artifact_list/evidence_list | "No attached artifact" vs unavailable/unknown |
| Handle, exact selected ref, preview contents | Is this the correct artifact? | existing artifact(key,handle), inline value, authorized record link; retain legacy filename-based predictions metadata but Stage 0 found no matching host route for that old client path; show unsupported/unavailable unless an actual resolver is verified; never invent a filename fetch | E inspect_artifacts | Loading → retry/close; missing handle not substitute other artifact |
| Prediction id/question/expected/generated/correct | What errors occurred? | supported predictions kind, existing incorrect-only filter | E structured table/list | per-field not recorded; incorrect-only empty only if actual complete preview |
| Source storage backend/bucket/key, date/checksum (if recorded), raw metadata | Where is original? | saved artifact metadata | A/D diagnostics/download | unknown/unavailable; never arbitrary file/URL from provider |
| Preview/export/filter | Retrieve relevant evidence | original supported data bounded based on existing access | E action/filter | size/unsupported warning, no truncated-as-complete |

### G. `record.summary` / `record.family` / `record.graph` / `record.diagnostics`

Reviewer: What evidence is persisted, related, or replayable? Entry existing linked saved record or records result; preserve record inspector parity. Primary action inspect relevant related evidence; not execute. Unassigned read-only: no write controls; record sections not observed transitions. Graph and list/table alternatives equally accessible. Acceptance: view related record labels, MLflow links and artifacts where present, family and graph nodes/edges, exact raw record and projections, interpret unknown backend status without assuming lack of experiment.

| Datum | Question | Source & transform | Priority/intent | Missing |
|---|---|---|---|---|
| Proposal/title, profile, assessment, hypothesis supported, metric/display fields, created | What was saved? | `/api/runs/{profile}/{record_id}` run.summary/record, text_panels | E finding/metric comparison when valid | unassessed/unknown, exact values visible |
| Proposal, research direction, assessment, rationale, text panels/next steps | What is rationale/next? | run.text_panels and next_steps; preserve labels | C decision/finding; details | no next step recorded; suggested never auto-run |
| Related records, family root direction, member titles/status/metric/time/link, source handoff | What is related? | backend.mongo.related_records, run.family.runs | C resource_list/lineage | no persisted family ID; no guessed membership |
| Graph nodes/edges and relation types, family graph | How related? | backend.neo4j, run.family.graph; list/graph accessible | A graph | empty vs backend disabled/unavailable |
| Canonical/projection/MLflow presence, links, artifacts | Is evidence retrievable? | backend summaries, known configured status; label projection missing separately | C status/evidence_list; technical store IDs A/D | unverified/unavailable, not research failure |
| Raw run record, related, Chroma, MLflow, other body | Reproduce/inspect originals | original inspector JSON | D diagnostics | explicitly unavailable; no secret expansion |

### H. `record.handoff` / `record.proposal_seed` — prepare follow-up (only eligible linked writable records)

Researcher: Carry forward an explicit proposal and evidence, not execute. Entry from recorded Next direction or Record tools; Back without unsaved data loss, switch/load drafts per record with explicit overwrite confirmation if needed. Primary action Save handoff/Save proposal seed; exact copy prompt/CLI secondary and current saved revision. Acceptance: select/edit snippets, preview, save/load/new draft, copy exact returned command, success/failure and server validation, disabled read-only.

| Datum | Question | Source & transform | Priority/intent | Missing |
|---|---|---|---|---|
| Source record/title, current draft vs saved ID/status | For which run? | scoped record, run.handoff/proposal_seed draft/saved | E objective/status | no eligible source → unavailable not direct API write |
| Handoff title, launch direction, suggested direction, rationale, user notes | What next and why? | existing typed inputs; label required vs optional per API | E title/launch; C rationale/notes/alternate; configure | show server validation, preserve input |
| Seed title, research direction, exact proposal template JSON and planning notes | Which exact proposal? | existing fields and JSON validation | E configure; C notes | invalid JSON actionable without saving; no inferred template |
| Included snippets (selected, editable title/body/source), prompt/seed preview | What evidence carried? | existing draft snippets and preview computation | C configure/evidence_list | no available snippets; preview not saved state |
| Saved drafts, load/new, save response, CLI command, original prompt | Reuse or launch later? | existing POST endpoints `/handoffs`, `/proposal-seeds`, response `copy_command`; saved current record only | E Save; C saved list, Copy prompt/CLI | pending, save failure, unavailable command; unsaved edits marked, exact copy only; never run |
 
### I. `archive.ask` — explicit evidence-based query (optional existing archive capability)

Reviewer: Can I find answer in saved evidence? Entry archive-only action; not a rendering-time LLM. Primary action Ask; reply attributed to AI and source references linked; if unavailable, show matching steps from response or existing evidence. Acceptance: ≤600 chars existing constraint, source steps navigate correctly, failed answer never hides evidence or invents a result.

| Datum | Question | Source & transform | Priority/intent | Missing |
|---|---|---|---|---|
| Scoped archive and question, pending/answer snippet | What did archive say? | existing `POST /runs/{key}/ask`, text/step citations | E configure/finding (AI interpretation) | no reply/error; inspect evidence alternative |
| Sources loop/step/title | Where to verify? | response.sources mapped to exact saved indices | E evidence_list | unresolved citations labeled; never fabricate |
 
### J. `system.health` / `system.storage` — source/device/admin diagnostics

Operator: What needs attention? Entry System button, return selected run/focus. Primary default read-only Refresh/Show diagnostics; orphan scan explicit separate route/sheet. No new admin permissions. Acceptance: devices online/offline/not available, diagnosis source profile and exact details, partial scan cannot delete, confirmation consequence exact, deletion outcome and errors shown. No deletion on load, retry or recommendation.

| Datum | Question | Source & transform | Priority/intent | Missing |
|---|---|---|---|---|
| Source availability/freshness, system profile status, worker name/online/stage | What unavailable/active? | `/workspace/devices`, workspace alerts, diagnostics profile facts | E monitor_health/resource_list | "Inventory unavailable", no offline inference |
| Profile load errors, backend configured/health, experiment/object counts and empty reasons | What prevents results? | `/api/diagnostics` actual fields | C status/diagnostics grouped by profile (avoid raw JSON first) | null counts unknown; error not zero; configured is not healthy |
| Orphan candidates by category/profile, complete/error status, pending protection | Is cleanup safe? | `POST /api/admin/orphans/scan`; existing totals and completeness | E intervention/status | incomplete/error → counts inconclusive + delete disabled, retry scan; zero complete → none |
| Delete confirmation text and affected scope; stop writers; rescan; actual deleted/errors | What changes? | existing `POST /api/admin/orphans/delete` confirm=true; server re-scan | E intervention action only after complete nonzero scan, no ambiguous replay | cancellation leaves data; failure explicit, re-scan needed; no success count invented |
| Raw source/diagnostic/scan response, IDs | Debug source | current diagnostic fields under disclosure | D diagnostics | bounded/unavailable; retain existing export only if supported |

## 4. Alternatives — materially different information architecture

A **Entity-first, outcome dossier** (recommend): persistent library on desktop; main selected entity with outcome then workflow/evidence/lineage, activity as optional details. At a glance best/qualification even if timeline long, mobile shows same order. Tasks: choose campaign → see objective/outcome (1); choose compare or inline trial → evidence (1–2); failed filter → choose job → reason (2); handoff from decision → edit/save (few). Costs: needs explicit aggregate semantics; don't synthesize a campaign winner, use last known valid evidence with attribution. If missing overview data, empty state proceeds to saved events not fake stats. Native components compose independent domain presentations. Offers stable legacy mapping.

B **Operations-first inbox and timeline**: default attention list of queued/running/blocked and latest reviewed/decision; clicking opens timeline anchored current stage, metric/result attached to stage. Efficient for busy workers (filter issues → select first failed), but old records and standalone results feel secondary; scientific comparison and finding provenance often require event navigation. Every domain maps lifecycle well only if real observed stages; legacy plan/study/record may have no activity. Accessibility timeline list straightforward; risk workflow becomes front-and-center clutter again. Suitable secondary workflow, not primary shell.

C **Analysis-first compare-and-query workbench**: primary multi-select resource table with metric dimensions and comparison pane, study questions as filters, evidence inspector and rows, quick saved selection. Best if analysts spend majority comparing formally comparable trials; requires scoped matching, explicit dimensions and query/comparability contract beyond many legacy data. Find failure → filter status → drill into stage; handoff/lineage cost extra; narrow viewport large tabular pressure and interaction complexity. Use comparison table as a context panel where valid, not default requiring all providers to publish rich metrics.

| Dimension | A dossier | B activity | C workbench |
|---|---|---|---|
| Orientation | Clear question/status/result | Current activity good, conclusion less direct | Analysis-first, little narrative context |
| Evidence truth | Small explicit facts, graceful unknown | Easy to equate status with success unless guarded | High risk of invalid cross-source comparison |
| Common task path | Select→read→evidence | Select queue; choose stage→result | Select cohort→filter→compare→detail |
| Extensibility | Generic semantic sections, sparse fallback | Needs chronological peer entities | Needs common typed dimensions/scale |
| Mobile/key access | Reading order linear; optional local table | Timeline list accessible, many events | Dense table/multi-selection tricky |
| Compatibility risk | Lowest; explicit old views remain | Legacy records lack stages | Largest since old semantics incomplete |
| Failure mode | Overconfident summary or stale last result | Workflow placeholders dominate | Misranking/unknowns become excluded silently |

Recommendation A, adopt B's operational timeline within Workflow and C's comparison/table in Trial/Compare. **Independent decision: approve A, with the amendments recorded at the end.** Request reviewer verify Stage 0 all actions/data parity, fixture baseline and current contracts. If major workflow changes owner approval required, preserve old behavior/default and return draft revised. Reviewer must record APPROVE/REVISE/BLOCK with actual evidence, unresolved concerns and assumptions; do not claim design approval or test success at this point.

## 5. Visual tokens and component rules (proposed, check contrasts at implementation)

Retain recognizable dark top bar and muted teal; restrained research-workspace visual rhythm, not copies of proprietary UI. Light page, document-like content on white, single borders/dividers; no decorative KPI counts/status chips. Numeric comparison section uses tabular digits and aligned labels; numbers are not larger than scientific caveats. Hero heading one per entity; long titles wrap without losing text. Body text 15–16px/1.5, headings 28–32/1.2 desktop and 24–26 narrow, h2 20/1.3, h3 16/1.4, captions 13–14/1.5; structured diagnostic mono 13 with local wrap/scroll and download. System fonts (Segoe UI/system-ui), no external asset dependency. Space scale 4,8,12,16,24,32,40; content padding 32 desktop, 24 tablet, 16 mobile, 12 at 320; gap 16–24; 6–8px focused control radius, 10px grouped surface max. Use 1 px separators and soft selection, minimal shadows; no nested cards. Large numbers only for actual target metrics, show units same line/wrap as needed. Prefer tables/stacked metric pairs over misleading decorative chart.

| Token intent | Proposed value | Use |
|---|---|---|
| surface / canvas / ink / muted | #FFFFFF / #F4F7FA / #192C43 / #455C73 | Body & scientific labels |
| topbar | #12293D | Brand and utility controls |
| accent / active tint | #116B61 / #E8F5F2 | Primary actions/selection; text not color-only |
| divider / interactive boundary | #DCE3EB / #72869A | Subtle decorative separators; strong outline for control affordance |
| focus | #185F95 | 3px + 2px offset, visible incl dark nav (light counterpart) |
| success | #176248 on #E1F4EA | Text/icon + measured complete, not hypothesis support by itself |
| pending/live | #245A96 on #E8F1FD | Text/icon and freshness |
| partial/attention | #8A4909 on #FFF2DA | Text reason and suggested non-effect recovery |
| failed/destructive | #9B2932 on #FFF0F1 | Text/icon, disabled reasons and confirmation |
| unavailable/stale/recorded | #455C73 on #EDF2F6 | Explicit distinctions, not "success" tones |

Validate text/non-text contrast WCAG targets and focus, no claim of computed pass until testing. Minimum 24x24 actionable target; prefer 44x44 on touch and frequent adjacent navigation. No hover-only action. Semantic heading hierarchy, main/nav/aside landmarks, keyboard skip link, native controls, dialogs, ARIA status for asynchronous feedback without repeating on polling; relationship visualization has labeled list alternative. At 1440 content max width ~1180 + library 280–310; 1024 library may collapse to 240 with main single column; 768 tablet library page/drawer; 390/320 full-width. Avoid horizontal page scroll, localized overflow for genuine two-dimensional comparisons with row/column headers; mobile cards/stacked numeric table retain values and labels. No sticky bar of warnings that consumes half the screen. Reduced motion respected, no auto-scrolling on background refresh.

## 6. Responsive wireframes — synthetic data, not published results

Illustrative data contract: two new domains with identical local run ID `trial-12` through scoped refs (rain provider vs soil provider); actual fixture values below intentionally synthetic. Rain MAE 0.42 mm candidate vs 0.81 mm raw paired readings, minimize, same 120 held-out pairs, difference −0.39 mm, no uncertainty interval; soil volumetric mean absolute error candidate 0.034 fraction (3.4% volumetric fraction) baseline 0.058 (5.8%; difference −2.4 percentage points), no mixing with rain. Native explicitly comparable scope only. Legacy historical weight study reports value 8 with no unit, no direction; show recorded 8, comparison unavailable. Worker Offline child blocked after prerequisite failure, no verified outcomes. Artifact response absent. No simulation metrics claim. Wireframes use same generic templates and composed sections.

### A. Desktop 1440×900 — rain campaign selected, measures first

```text
┌ Researcher ─ Runs ─────────────────────────── Updated 15:40   Refresh  System ┐
│ Search runs / filters              │ Campaign / Rainfall gauge calibration      │
│ [Campaign tree] [All runs]         │ Completed • External measurement • Dec 23   │
│ [Find runs…                  ]     │ Other sources: 2 unavailable [Details]    │
│ [Source▾] [Status▾] [More filters] │ Compare calibrated and raw rainfall gauges │
│                                    │ using a held-out reference.                 │
│ ▼ Campaigns                        │ Overview  Workflow  Evidence  Record tools │
│   ▾ Rainfall gauge calibration     │───────────────────────────────────────────│
│      Held-out trial 12   selected  │ MEAN ABSOLUTE ERROR   lower is better      │
│      Model fit (recorded)         │ Calibrated   0.42 mm     Raw   0.81 mm     │
│   ▸ Moisture probe calibration    │ Difference −0.39 mm                       │
│                                    │ Same 120 held-out paired gauge readings.   │
│ ▼ Standalone                       │ One split; no interval recorded.            │
│   Offline parent    Failed         │ [Inspect held-out readings]                 │
│   Offline child     Blocked        │                                           │
│ ▼ Unlinked records                 │ Recorded interpretation                    │
│   Historical weigh station        │ Offset correction reduced error here.       │
│                                    │ Not proof of generalization.                │
│                                    │ Next: Repeat on independent readings        │
│                                    │ Proposed only; no follow-up launched.       │
│                                    │ [Review recommendation] [Copy link]         │
│                                    │ ▸ Provenance  ▸ Other measures  ▸ Details  │
└────────────────────────────────────┴───────────────────────────────────────────┘
```

Notes: this title/result only appears with supported domain facts, not generated on frontend. Source alert summary only compact if unrelated; selected source failure promoted. No generic metric-count cards or eight unused phase placeholders ahead of result.

### B. Desktop — workflow / actual failure, not completion

```text
│ Browse…                          │ Offline child    BLOCKED • queue • observed 15:40
│ Needs attention ✓                │ Overview  [Workflow]  Evidence
│   Offline parent [Failed]         │ Prerequisite "Offline parent" failed.
│ > Offline child  [Blocked]        │ No child experiment started; no verified outcome.
│                                   │ [Inspect prerequisite]   Refresh
│                                   │ ── Planned stages (0 verified of 3 configured) ──
│                                   │ ● Prepare — Blocked — waiting for prerequisite
│                                   │ ○ Execute — Pending, not observed
│                                   │ ○ Publish — Pending, not observed
│                                   │ Selected Prepare   Outcome | Changes | State | Artifacts
│                                   │ Worker: unassigned  • attempt not recorded
│                                   │ ▸ Current job settings  ▸ Recorded events
```

If actual stage total unavailable, don't show 0/3. No automatic retry/run controls. In workflow mode phase diagram may expand only where true chronology, with text alternative. For graph history choose loop and relevant saved event; prior steps not recorded remain unknown. Avoid "execute failed" if blocked before execute.

### C. Tablet 768×1024 — soil evidence comparison

```text
┌ Researcher    [Runs]                  [Refresh] [System] ┐
│ Moisture probe calibration                                │
│ Completed • synthetic soil study • 23 Dec                │
│ Overview | Workflow | Evidence | More                    │
│                                                          │
│ Volumetric moisture mean absolute error                  │
│ Lower is better • paired held-out soil measurements      │
│ Candidate        0.034 fraction (3.4%)                   │
│ Raw reference    0.058 fraction (5.8%)                   │
│ Difference       −0.024 fraction (−2.4 percentage points)│
│ No artifact supplied; comparison scope known,            │
│ uncertainty interval not recorded.                       │
│ [View recorded results]                                  │
│                                                          │
│ ▸ Other measures and provenance                         │
│ ▸ Workflow (1 recorded evaluation)                       │
└──────────────────────────────────────────────────────────┘
```

Fraction is not a count; render one conversion once if explicit format. If provider only supplies legacy `format:ratio`, show original raw fraction + existing percent display, do not compute comparison semantics without explicit protocol/objective. If no comparison known, remove difference row and say why.

### D. Mobile 390×844 / 320 CSS px — outcome and evidence

```text
┌ Researcher       [⋯ System] ┐
│ [‹ Runs]       [Refresh]    │
│ Moisture probe calibration  │
│ Completed · observed Dec 23│
│ [Overview] [Workflow]      │
│ [Evidence] [More ▾]         │
│                             │
│ Volumetric moisture error   │
│ Lower is better             │
│ Candidate                   │
│ 0.034 fraction · 3.4%       │
│ Raw baseline                │
│ 0.058 fraction · 5.8%       │
│ Difference −2.4 pp          │
│ Same held-out pairs         │
│ No interval recorded.       │
│ No artifact supplied.       │
│ [See saved evaluation]      │
│ ▸ Provenance                │
│ ▸ Workflow (1 saved event)  │
└─────────────────────────────┘
```

At 320 wrap title, unit, caveat, and two-row tabs; no tiny truncated metrics or ellipsis of mandatory qualifiers. More menu with accessible named semantic buttons, never hide main action. Run drawer/page full width with search and labeled filters; back restores result focus. Artifact full-modal/sheet shows source/preview; errors-only uses typed checkbox; Downloads available only on loaded data; no sideways page scroll.

### E. Failure/legacy states — all widths, useful same shell

```text
Rainfall gauge calibration   Last known • stale (15:40)
Current source timed out. Values below are from the last successful response;
they may not be current. [Retry source]   [Browse other runs]
Last known recorded MAE 0.42 mm [Evidence previously available]
────────────────────────────────
Artifact: Held-out readings
Unable to load this artifact (source unavailable).
No data was downloaded. [Retry] [Close]
Close returns to the exact supporting link.
────────────────────────────────
Historical weigh station
Recorded, no verified workflow history.
Recorded metric: 8 (unit/direction not recorded).
No baseline/protocol recorded; not comparable.
[Open original saved evidence]   ▸ Record details
────────────────────────────────
No matching runs for "legacy test" / filtered profile.
[Clear filters] (different from source unavailable)
────────────────────────────────
System / Storage cleanup
SCAN INCOMPLETE — graph storage unavailable.
Counts are inconclusive. Deletion disabled.
Resolve source and scan again. Stop writers before deletion.
[Scan again] [Delete orphans — disabled] ▸ Technical details
```

Loading: stable header and bounded skeleton/explicit loading message; no blank zero metric or cross-resource remnants; navigation usable. Malformed native section: "This section is unavailable; original evidence is available" plus link; valid siblings remain. Unsupported root envelope/version/identity → legacy adapter fallback with honest notice; no routine raw JSON dashboard. Partial data: show actual positive evidence and failed/missing counts with denominator only if known; no implied scientific success. Action errors retain validated draft and source identity; unknown effect outcome requires refresh/reconciliation, no automatic resubmit. Native comparison synthetic example A/B above assumes declared protocol/units/direction and known source; legacy fixture does not.

### F. Writable saved record follow-up (desktop/modal tablet/full mobile)

```text
Rainfall gauge calibration / Next direction (saved record)
Prepare a handoff — does not launch a run
Title [Independent reference replication]
Launch direction [Evaluate a new independent rain gauge split …]
▸ Suggested direction / rationale / notes
Included evidence [✓ Held-out results] [✓ Protocol] [ ] Logs
▸ Edit selected snippets
Prompt preview (not yet saved)
[Save handoff]   [Copy prompt]
Saved revision: none — CLI command not available until saved.
▸ Saved handoffs [Load…] [New from run]
```

Proposal seed distinct form: explicit JSON editor/plain text with validation, title/direction, notes/snippets/preview, Save seed and copy exact CLI returned by service. No new launch action. Preserve all existing fields and actions including loading saved revisions. At mobile form field order same, primary action visible after preview; no accidental auto-submit or sticky controls over inputs. On failed save show server error, retain input; pending disables duplicate submit; selected source change blocks old response from update.

## 7. State/actions, accessibility, and acceptance gates

- Semantic facts and status contract must distinguish transport (loading/empty/error), semantic (ready/partial/stale/unavailable/error), lifecycle (queued/running/completed/failed/blocked/stopped/recorded), epistemic (observed/proposed/verified/inconclusive). A source reporting numerical score does not establish hypothesis support or comparability.
- Only registered shell actions invoke pre-existing command/read service; no provider URL/markup/script, relative path invention, dynamic import, arbitrary expressions or DB writes. Action labels describe effect; availability determined by scope, live state and host handlers. Handoff/seed save not execute; confirmation for orphan deletion still rescan, no stale deletion based on client count. Unknown action unsupported state and preserved original evidence. Archive Ask remains explicit query, never auto LLM in renderer. Preserve API-only brainstorm operations; separate product decision for adding UI.
- For keyboard: search/filter labels, accessible route selection; selected item announced; next/previous focus retained after rerender; default meaningful heading after user navigation, background/polling never steals. Dialog traps/restores focus, close Escape, reduced motion, status live only material changes. Graph has edge/node list and chart/table value parity. Verify text 4.5:1 / large and non-text 3:1, 24px min (prefer 44px), 320/reflow, zoom 200/400%, high contrast, keyboard and screen reader where available; axe alone insufficient.
- Task tests: paired actual local fixture old no-hints, legacy ratio/count and strict existing hints, synthetic semantic provider; same raw IDs/different scope, empty/large long label, missing artifacts/invalid version or section, delay/race, blocked/running/completed and partial, lifecycle and provenance, link back, search, timeline/loop/stage, state export, prediction filters, handoff & seed drafts only on disposable writable store, admin scan/cancel/delete/incomplete with disposable fixtures. Keep legacy browser smoke and original test suite; compare actual screenshot hierarchy at all five viewports (1440×900,1024×768,768×1024,390×844,320 CSS px), keyboard task path and accessibility. Verify old routes including `navigator.app:app`, custom legacy app subset, provider IDs/links and actual inline/opaque-handle predictions. Stage 0 found legacy filename-style prediction path emitted by JS but no host endpoint; preserve metadata and explicit unavailable state, don't claim lookup works or add an arbitrary path resolver. Screenshot review by independent critic, task review by independent fresh actor; scores/observations not self-approval. Report unavailable live integrations and screen readers. Existing scope intentionally excludes redesign of graph runtime, storage, network settings, auth or provider execution.
- Legacy migration: explicit reversible opt-in route/query/switch with current UI served intact, same backend APIs; test existing copied hash links in both, preserve new view selection or safe fallback to old URL with run/loop/step/view. Do not delete old CSS/JS/routes/default, do not alter journals/metadata/provider manifests. On affected view corrupt native data, adapter fallback; whole UI switch back needs zero data migrations. Distinguish legacy defaults before parity, avoid switching default without Stage 6 decision. Deployment not authorized by draft.

## 8. Gate record and open questions

- Stage 0 passed on 3fa8900 and inventory committed bfd8632; reviewer reconciles all route IDs and existing commands. Old filename-style predictions route unsupported in this checkout (preserve metadata and don't claim fetch). Compare new test baseline to Stage 0's recorded fixture/performance. Primary/secondary compatibility identity cannot depend on invented provider names; external configured integrations absent from workspace are **not verified**.
- Stage 0 confirms no brainstorm UI (API alone present). Explicit autorun/execute effects remain API-compatible; no new execute action without owner approval. Confirm supported record and lineage payloads and absence of direct artifact URL exposure outside existing established read path. Stage 2 schema must precisely define stable refs, identities, revision, slots and actions; this is a design-level IA, not an already valid schema.
- Candidate scope: routine legacy mappings and native presentation composition only; exceptional graph/chart/matrix renderers if justified by real fixture and approved capability. Existing graph and trends still need parity; graph table is first accessible fallback.
- Independent reviewers approved the single main outcome hierarchy and additive slot routing subject to the parity conditions below. Validate disclosure with actual rendered screenshot/task evidence during UI stages; this is not yet implementation or browser approval.

### State ownership and identity matrix (review amendment)

| View | Authoritative required data / reference | Owning state and lifetime | Incomplete behavior |
|---|---|---|---|
| Library | Source tuple, existing route key, title/status or known absence; parent/child same scope | Shell fetch/revision + route, filter/search/branch/scroll persisted as shell preference; source data read-only | Partial lists retain healthy sources and label unavailable; no ambiguous bare-ID selection |
| Overview, workflow and selected step/trial | Scoped route key, current detail/loop/step index or stable stage identity, captured source revision where available | Shell selection, pending load/cancellation, browser history, loop & follow setting; renderer only local disclosure/table sort/filter | Source/step missing→unavailable or known last revision stale; no cross-resource payload reuse |
| Evidence list/preview | Scope of selected provider/resource plus existing safe handle or inline value, evidence type/label | Shell/controller binds requested evidence and request id; dialog local filter/scroll and trigger focus; artifact authoritative read-only | Unsupported/missing preview explicit; original metadata remains; close cancels/ignores late response |
| Record and follow-up | Exact tuple (profile_name,record_id) and eligible writable saved record; existing server draft/saved payload | Shell record scope, controller draft and in-flight save keyed by resource/action; component local field editing and preview; server owns saved revision/command | Unassigned read-only; missing draft/record/command explicit; retained edits on failure, no cross-record save |
| Archive Ask | Exact archive ID, bounded question (1–600 chars), response sources loop/step | Shell selected archive, controller in-flight response bound to request/selection; component question text and open/closed; provider result read-only | No implicit call, unavailable explicitly and source inspection retained |
| System and storage | Source/device/profile identities and actual diagnostics response; deletion only current complete nonzero authoritative scan + confirmation | Shell/system dialog; controller scan/delete pending, confirmed scope, exact response and errors; backend authority, no optimistic deletion | Incomplete/expired/uncertain scan blocks delete; refresh/re-scan; never hide errors or reroute effect |

Design reviewer independent decision: **APPROVE choice A conditional on these routine amendments** (review acknowledged after Stage 0 passed; reviewer checked Stage 0 inventory and spec §§2/5/8). Amendments applied: ownership/ref/data matrix above and explicit API-only brainstorm/unsupported legacy filename preview. Scope/rollout and implementation gates remain independent; no real deployed-provider or user-study claim.

### Independent task-path design sweep (Stage 1 B)

Decision: **APPROVE** with the following explicit acceptance refinements, incorporated in the implementation gates. A second reviewer walked the desktop and narrow task flows, including namespaced selection, workflow failure/prerequisite, artifact focus restoration, record tools, archive Ask and complete/incomplete maintenance scan. This is a design walkthrough, not rendered-software testing.

1. Selected trial/step identity and campaign breadcrumb must both be clear; mobile includes a parent/back link. Copy link and actions target the selected resource/view, never the parent by accident.
2. Select a baseline/peer only within an explicitly comparable protocol/cohort; use one contextual selection action, with no rank or delta if comparability is unknown.
3. Malformed native root fallback is offered only when usable legacy detail exists; a malformed strict legacy provider can return 404, so show a controlled source error instead of promising evidence.

Actual browser verification, accessibility, and independent visual/task scoring are reserved for implemented UI stages. No user approval of a default UI replacement or live deployment is implied.

### Regression gate

Fresh disposable runtime and full constrained graph/test suite: `python -m coverage run -m pytest -q tests navigator`, `coverage combine`, `coverage report --skip-covered` (all exit 0). **583 passed, 114.26 s, 83.38% combined branch/statement coverage**. Logs `/tmp/ux-stage1-tests-ITG1/`. Stage 1 changed documentation only; dynamic review was a task-path walkthrough, not a browser validation of unimplemented screens. Stage 0's actual browser results remain the code baseline. **Stage 1 gate passed**; begin contracts and compatibility.
