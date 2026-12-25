# Current architecture and extension boundaries

This describes the implementation, not the proposed future architecture.

- **Base SDK (`researcher/`):** dependency-free campaign runner, manifest and JSON contracts, subprocess provider bridge, durable SQLite evidence journal. Consumers should import the documented public `researcher` API. Optional execution extras expose the durable queue SDK.
- **Graph application (`core/application.py`):** initializes graph state, invokes the configured pipeline, records outcomes, coordinates top-level continuation and director decisions. Entry points inject reporting/CLI callbacks and do not own provider orchestration. `core/campaigns.py` composes runs; `core/graph/builder.py` owns graph transitions and checkpoints. Neither graph nor application imports CLI or web modules.
- **Extension stages (`core/graph/stages.py`):** profile-scoped manifests, validated forward-only branches, bounded retry policies, prerequisites, finite JSON inputs, namespaced outputs, successful completion ledger and fenced result recovery. The provider process receives only declared inputs. There is no arbitrary graph injection or direct mutation of other stage outputs. Built-in stages retain their existing public IDs and legacy supervisor contracts. See [providers](providers.md).
- **Execution:** `researcher/execution/` owns durable queue/worker lifecycle; graph task submission uses `core/plugins/execution.py` and sync, detached local and Ray adapters. The common `researcher.execution.lifecycle` contract has submit, observe, report, capability-aware cancel and recover (reattach); queue claims are runtime-owned and fenced. Queue resume is explicit replay, not recover. Local graph supervisors own process identity and the immutable attempt ledger; managed Ray tasks are actor-owned and reattach only while the matching actor survives. Legacy handles are observational when control cannot be verified. Never assume an unknown observation permits replay.
- **Storage and memory:** `researcher/storage.py` centralizes supported file access; `core/memory/`, `core/artifacts/` and `core/results.py` own existing persistent records and projections. Managed graph runs commit canonical results before tracking, with scoped identities and replayable projection intents. Memory, tracking and artifact projections have independent delivery state; unknown effects require reconciliation. See [storage](storage.md). Graph checkpoints and SDK journals are evidence, not substitutes for the domain's artifact store.
- **Explorer (`web/`, `navigator/`):** read-side projections and existing UI paths. Providers use existing explorer capabilities and presentation metadata; new arbitrary renderer registration is not currently supported. UI redesign deferred.

## AI-authored extension workflow

1. Start with [SDK reference](sdk.md), [provider protocol](providers.md) and the installed contract schemas (`researcher.schema(...)`). Determine required capabilities; do not import private core internals from external providers.
2. Implement the smallest provider that meets the contract in its own repository/environment; add a deterministic offline fixture proving the response and invalid cases.
3. Validate manifest/required methods, inspect campaign strictly, exercise a full run and resume, inspect the resulting journal. For graph stages use the profile-scoped declaration and explicit checked outputs; do not patch framework state, lineage or application navigation.
4. Preserve existing v1 method/wire compatibility and document every new field. Perform a static contract sweep and independent runtime/failure sweep.
5. If a capability is missing, request an additive framework contract instead of bypassing a boundary. Do not pretend unimplemented backend or UI capabilities exist.

See [phase records](refactor/) for implementation and validation status, and [compatibility notes](compatibility.md) for behavior differences and deployment constraints.

- **Observability:** `researcher/events.py` owns a dependency-free scoped
  correlation context and structured event logger. CLI and graph stages,
  provider calls, local/detached worker environment, queue stages, LLM
  accounting and projection delivery contribute observational events while
  canonical state, worker leases and provider protocol remain separate.
  Remote measurements are unknown unless actually supplied by the worker.
