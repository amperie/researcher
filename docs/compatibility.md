# Compatibility and rollback notes

Supported public protocol remains `researcher/1`; existing manifest fields, methods, SDK calls, CLI flags and endpoint paths are preserved. The base SDK adds no dependencies. New strict validation and custom-stage declarations are opt-in. See [SDK](sdk.md) and [providers](providers.md). New incompatible extension semantics require an explicit new version; never silently reinterpret a legacy provider response.

Intentional correctness changes:
- Missing, failed, nonfinite or incompatible metric evidence no longer generates a winner; known loss/error metrics rank lower-is-better. Unknown legacy metric direction is still assumed maximize with a warning. Hypothesis support requires an explicit result or valid threshold; absent criteria remain unverified.
- Scoped checkpoints are immutable revisions; old aliases remain readable, but ambiguous automatic resume is refused. Existing historical files stay distinct, and unambiguous old stored records are associated with matching runs.
- Step journal replay is fenced, with explicit reconciliation for unknown external effects. Legacy reported errors retain v1 retry behavior; new provider authors should use `recovery_policy: reconcile`.
- A dependency-blocked queue job is still queued at the raw v1 API; the UI and normalized observation expose the blocked reason. Incomplete scientific results are identified as partial rather than successful.
- Custom stages remain linear by default; opt-in forward-only branching and bounded explicit-no-effect retry are validated. Arbitrary cyclic pipelines and UI widgets are not supported.

Graph async submissions now reserve a directory and attempt before dispatch. Same request reattaches; different work needs a new job identity. Historical directories remain readable, but ambiguous active or lost attempts must be reconciled rather than overwritten. Legacy Ray actors are not upgraded in place; managed attempts use a separately named actor. Normal termination controls only the owned process/group; daemonized sessions, force-killed remote guards and unavailable actors cannot be certified remotely. For strict queue jobs, ambiguous failure requires operator reconciliation; jobs without the setting retain legacy retry semantics.

Stop old writers before upgrading a journal. Back up stores/checkpoints, preserve old provider manifests, use one-version-at-a-time writers; never revert across pending reservations without first reconciling external effects. No production store migration or deployed provider test has been performed here; use sanitized copies for validation. The original git branch remains available. See individual [phase records](refactor/) for specific recovery and remaining compatibility gaps.

## Additive extension changes

A new named contract starts with a published, versioned schema, supported
entry points, ownership rules, failure semantics and valid/invalid fixtures.
Introduce it as opt-in when it adds validation; preserve old wire payloads,
historic records, routes and calling patterns. If existing meanings must
change incompatibly, propose a new API version and a coexisting compatibility
adapter. Document conversion, rollback and dual-version tests; do not retire
old APIs without explicit owner approval and a verified migration.

Managed storage and reproducibility sidecars preserve old scientific result
shape and historic identifiers. The new canonical stores must be backed up
and their pending projections reconciled before rollback. Reproducibility
strict mode and durable artifact spool are opt-in. Use the [extension
authoring index](extensibility/index.md), run old fixtures and new negative
cases in CI, and maintain the dependency-free base SDK.

## Semantic workspace rollout

The opt-in `/ui` application consumes the independent
`researcher.presentation/1` contract through a scoped host adapter. The original
`/` UI, public REST paths, provider transport `researcher/1`, and legacy
`researcher/view/1` remain usable. Existing plugins and stored journals require
no conversion. Opening a presentation never launches research, changes saved
science, or invokes Ask. Legacy hints are rendered from actual saved evidence;
unknown protocol/direction/comparability is not assumed to rank outcomes.

Opt into richer native presentations only via explicit manifest capability
discovery, strict public contract validation, and existing registered models.
Use the [normative UX specification](ux-engineering.md),
[authoring guide](extensibility/semantic-presentation.md), and
[Explorer verification instructions](../web/README.md). Provider declarations
do not authorize writes or arbitrary frontend code. User-triggered record
and maintenance operations use the existing application services.

Rolling back this UI requires no data migration: navigate to `/` and use its
existing routes. Do not switch the default until the documented test and
independent UX gates are satisfied. External integrations that are unavailable
in the test environment remain unverified.
