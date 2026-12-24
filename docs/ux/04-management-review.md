# Stage 4 — saved-record, archive and system parity workstream

Scope: migration of the existing record inspector, archive Ask and system/storage controls from the original UI. Changes use the existing framework REST operations only, through explicitly named typed API-client methods; no plugin declaration may add a command, run, mutation endpoint or write capability. The legacy workspace remains unchanged.

## Functional migration

- A saved-record inspector resolves the exact selected profile and record ID. Summary, saved text panels, related records, artifacts, family and graph relationships, storage projections and original JSON remain visible. Browser-opening artifact/MLflow URLs must be explicit HTTP(S) links; other recorded URIs remain inspectable metadata. Graph relationships are presented as accessible node/edge listings in the inspector; the shared registered graph renderer continues to serve the semantic Diagnostics view.
- Handoff and proposal-seed editors support saved/draft load, editable fields and selected snippets, prompt preview, valid non-empty JSON proposal templates, save/update through existing endpoints, persisted CLI command copying, and suggested next-step command copying. Unsaved edits cannot be confused with a saved command. Scope mismatches and invalid response ownership are explicitly rejected; unconfirmed saves cannot be retried without reopening the inspector.
- Archive Ask uses the existing archive-specific endpoint, bounds question length to the existing API limit and delivers the answer as inert text. Matching citations navigate to explicit loop/step within the selected archive. An unavailable answer leaves the saved evidence accessible.
- System controls use existing worker inventory and backend diagnostics; orphan scans explicitly distinguish complete from inconclusive results. A complete nonempty scan, a distinct review action and affirmative stop-writers/irreversibility confirmation are required before the existing rescan-and-delete endpoint may be called. Deletion reports counts and still requires a rescan to verify storage. In-progress writes cannot be dismissed using dialog Close/Escape.
- Native record and storage controls share the framework-owned modal and API client, not plugin frontends. No new backend authority, research launch or deployment was introduced.

## Dynamic regression and defects

2026-12-23, local pinned Chromium 143, Playwright 1.57, real disposable app fixture. Actual local Mongo adapter uses mongomock; artifact file storage is isolated temporary filesystem; archive answer is synthetic (no model call); queue only reports stored fixture lifecycle/heartbeat.

| Test | Observed outcome |
|---|---|
| Record inspector save/update/reload and command clipboard; proposal seed non-object/empty JSON disabled, valid template saves | Passed |
| Archive Ask and exact archived citation stage navigation | Passed |
| System diagnostics and real disposable orphan scan, explicit review/cancel/consent, delete and empty rescan | Passed |
| Incomplete scan reports inconclusive and makes no deletion request | Passed |
| 320px mobile archive, system, and saved-seed forms; tested Axe WCAG 2/2.1 A/AA; keyboard cancel and focus restoration | Passed; zero violations in those tested states |
| Unconfirmed save preserves edits and requires reopening rather than blind retry | Passed |

**6 passed in 15.0s**, local output `/tmp/ui-management-log3` (ephemeral). TypeScript build and boundary checks (including six negative checker tests from the separate static review) passed during the workstream.

Confirmed bugs found and fixed in these iterations:

- **High usability/functionality:** opening global System before initial listing selection completed could dismiss the dialog while an operator was scanning or checking a deletion result. The shell navigation workstream fixed initial implicit selection so this global modal survives; actual complete scan/delete/rescan now passes.
- **Serious automated accessibility:** mobile prompt preview was a scrollable unfocusable region. Added keyboard focus and accessible labels to prompt and raw JSON/document preformatted previews; mobile axe retest passed.
- **High action correctness:** a failed network response cannot establish that a create/update was not persisted. New record composer retains draft edits but disables further save after an unconfirmed response until fresh inspector read; regression verifies no second mutation.
- **Medium action clarity:** edited saved items previously could present a stale command. Command is not copyable until current edits are saved; test verifies this before and after saving.
- **Medium presentation:** distinguish primary save/Ask from destructive rescan/delete and correctly singularize worker/profile inventory status.

Actual deployed external database, artifact-storage, AI/model provider or worker integrations were not configured here and are **NOT VERIFIED**. This report is author-workstream verification, not the independent UX task critic report. Independent final task and visual reviews and the full cross-workstream regression gate are separate.
