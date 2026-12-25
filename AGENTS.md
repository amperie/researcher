# Framework and extension work

Start with [AI extension authoring](docs/extensibility/index.md). Read [SDK](docs/sdk.md), [provider contracts](docs/providers.md), and [scheduling](docs/scheduling.md) before changing extensions. External providers should live outside this repository and use only the public wire contract; do not import implementation modules or modify core just to add a domain operation. Prefer minimal declared capabilities, versioned manifests, explicit metric definitions, deterministic offline tests, provider idempotency, and bounded calls. Do not overwrite framework-owned checkpoint, lifecycle or lineage fields. Keep `_view` transient; no direct UI/storage coupling.

Use `validate_provider` and `inspect_campaign(strict=True)` with new extensions, then test the actual subprocess protocol, run/resume and failure paths in a temporary journal. Preserve v1 wire shapes and CLI/REST compatibility. Additive APIs first; never silently invalidate historic records or existing providers. Run dependency-free SDK tests and full graph tests with coverage, then two separate static and dynamic bug sweeps before claiming compatibility. Preserve the existing private repository-boundary check and never commit runtime artifacts. No deployment or real provider mutation without permission. UI changes must follow the dedicated semantic UX specification and remain isolated from domain execution/storage.

## Semantic UI work

The normative [UX engineering specification](docs/ux-engineering.md) governs the
opt-in semantic workspace. Read the [public semantic presentation contract and
authoring guide](docs/extensibility/semantic-presentation.md) and
[component catalog](researcher/semantic-catalog-v1.json) before adding presentation
capabilities. Plugins declare semantic data, not custom frontend code, markup,
styles, routes, network calls, or arbitrary actions. New reusable components
require the specification's explicit versioned capability and registration
process; do not add ad hoc plugin cases or bypass the host's scope, validation,
or revision checks.

For UI changes, run `npm run check:generated`, `npm run check:ui`,
`npm run build:ui`, `npm run check:boundaries`, `npm run test:compiler`, and
`npm run test:ui`, in addition to existing Python/legacy browser gates. Preserve
the original workspace at `/` until the documented acceptance and independent
review gates pass; the semantic preview is at `/ui`. For current migration
status and verified/unverified scope, see [the UX audit](docs/ux/06-final-audit.md) and intermediate [checkpoint](docs/ux/03-engine-checkpoint.md).
