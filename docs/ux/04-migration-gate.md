# Stage 4 — migrated workflow parity and rollback

The new semantic workspace is served at `/ui`; existing workspace `/`,
legacy assets, provider interfaces, runner interfaces, API routes and data
stores remain intact. No deployment or data migration is required. The new
workspace uses framework-owned diagnostic tools for existing REST actions and
the declarative renderer for scientific presentation. It does not add provider
frontend code, invent scientific interpretations, or execute arbitrary actions.

| Workflow | New UI | Fixture verification |
| --- | --- | --- |
| Browse, search, filter, group, exact links | Consistent scoped library, campaign tree, sources, status and saved-record filters; old fragments resolve with explicit failure/retry | Large listing, colliding provider keys, deep links, stale/failed listing and Back/Forward tests |
| Live queue and workflow | Existing events through compatibility adapter; current/previous recorded steps, state and changes | Actual disposable queue status/lifecycle; blocked/cancelled/failed and completed states |
| Research outcomes | Four views, deterministic component registry, explicit comparability/qualification, original evidence | Native transit and gallery; legacy historical metrics and optional metadata; malformed and missing sources |
| Artifacts, predictions and JSON | Revision-scoped evidence inspector, downloads, prediction filters, raw original and state views | Actual provider subprocess artifacts and journal fixture; stale/forged refs and failed retrieval |
| Saved records | Summary, artifacts, family, graph/storage, handoff, seed, JSON; explicit drafts, copy prompt/CLI | Disposable record store, exact linked record ID/profile, new and edited handoff/seed, confirmation and keyboard |
| Archive Ask | Explicit user input and exact scope-bound historical citation navigation | Synthetic AI backend response; no real model request |
| System | Workers, backend diagnostics, orphan scan, explicit review/confirmation, rescan-delete, verify | Actual disposable artifact backend (synthetic vector/graph), incomplete and malformed report rejection; no production mutation |

See [static engine review](03-static-engine-review.md), [shell adversarial
review](04-shell-dynamic-review.md), and [record and system review](04-management-review.md)
for defects reproduced and resolved, plus final stage reviews for later fixes.
Stage 3 and 4 workstreams overlapped; checkpoints preserve prior stages and
cross-workstream integration was tested before final rollout assessment.
The original record/journal/source endpoints are not replaced. If a provider
has richer presentation requirements, publish the optional semantic capability;
no existing provider migration is required. Actual externally deployed providers,
services and workers are not accessible in this fixture sandbox and are not
verified. No expensive experiment, database reset, external plugin repo change,
or scientific result change occurred.
