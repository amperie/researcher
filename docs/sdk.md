# Researcher SDK: author, validate, execute, inspect

The supported base dependency-free SDK is `researcher`. Install Python 3.12+ and `pip install .` in the framework repository, or install its wheel. No graph, database server, model API or UI is required. Use the optional `.[queue]` for `researcher.execution`, `.[graph]` for the checkout-based research graph and Explorer. Keep provider code in a separate directory/repository; use only the public SDK and documented wire contracts. Do not import internal graph nodes, web modules, storage backends, or private helpers into external producers.

## Five-minute quickstart

```python
from researcher import Plugin, inspect_campaign, inspect_journal, run, journal_steps

plan = inspect_campaign("examples/mae.json", strict=True)
print(plan.key, plan.steps)
run("examples/mae.json", "example.db", limit=1)
final = run("examples/mae.json", "example.db")  # resume without repeating committed steps
print(inspect_journal("example.db").completed_steps, final)
for step, evidence in journal_steps("example.db"):
    print(step, evidence.get("_view", {}).get("title"))
print(Plugin("examples/provider.json").manifest.methods)
```

CLI equivalent: `python -m researcher examples/mae.json --db example.db --limit 1`, then remove the limit to resume. `limit` is the maximum total committed steps, not a number of additional steps. `limit=0` performs validation and returns initial/existing evidence without calling a provider. Use `run` with the same manifest, campaign and location to resume. New or deliberately modified input uses a separate DB. The v1 campaign identity still hashes spec and provider metadata, not source/data bytes. Separate reproducibility manifests record bounded local input observations and optionally compare them on resume; declare and pin all other inputs yourself.

## Public entry points

| API | Purpose | Return / boundary |
|---|---|---|
| `Plugin(manifest)` | Load and validate one trusted executable | `.manifest` is `ProviderManifest`; `.spec` retains original v1 unknown fields; `.methods`, `.timeout`, `.command` retain legacy meaning |
| `Plugin.supports(*methods)` | Discover declared methods | Boolean; no invocation |
| `Plugin.call(method, **params)` | Invoke any declared method | Decoded JSON result; raises on undeclared, nonzero exit, timeout, malformed reply |
| `validate_provider(manifest, *, required_methods=())` | Static manifest/capability preflight | `ProviderManifest`; descriptive `ContractError` for missing methods |
| `inspect_campaign(campaign, *, strict=False)` | Validate all provider references and methods before execution | `CampaignInfo` with digest, provider manifest metadata, ordered `StepInfo`, batch indicator; strict mode requires object config, valid recovery policy and static host working directory/SSH declarations; no subprocess or journal writes |
| `run(campaign, db, *, limit=None)` | Execute/resume campaign | Last complete shallow state dictionary; transient `_view` is returned for the last step but not passed to the next |
| `inspect_journal(db)` | Read consistent completed state and pending reservation | `JournalInfo`; no journal creation; `FileNotFoundError` if missing, state `None` if nothing committed |
| `journal_steps(db)` | Inspect evidence | Iterator of `(one_based_step, state)` snapshots including `_view` |
| `CampaignJournal(db).allow_replay(step, campaign, reservation_id=..., confirm=True)` | Explicit recovery of reconciled expired reservation | No return; requires exact pending identity and operator decision |

Validation exceptions `ContractError` subclass `ValueError`; provider process/protocol `ProviderError` subclasses `RuntimeError`. Existing `FileNotFoundError`, `json.JSONDecodeError`, `subprocess.TimeoutExpired`, and `TypeError` remain possible at the corresponding boundary. `CampaignBusy` means another caller owns a step; retry later. `CampaignRecoveryRequired` means an expired/changed fence and potentially unknown external effects; do not retry blindly. Inspect pending metadata, reconcile effects, then explicitly permit replay. Use `info = inspect_journal(db)` and `CampaignJournal(info.path)` to act on the exact resolved journal. Pass `info.pending["step"]`, `info.pending["campaign"]` and `reservation_id=info.pending["reservation_id"]` only after operator approval and expiry. See [recovery](refactor/02-durability.md). Always provide a finite queue wait timeout where operationally appropriate. `Plugin.call` invokes arbitrary methods and does not create a journal; use `run` for durable step completion.

## Queue SDK (optional)

See [scheduling](scheduling.md) for the full execution configuration and examples. `from researcher.execution.sdk import Researcher, Job, JobFailed`. The owner submits a task with supported options, returns a job reference; `job.status()` reads state, `job.events()` reads event log, `job.wait(timeout=..., poll=...)` waits for terminal state, `job.result(timeout=...)` returns results or raises `JobFailed`, `job.cancel()`, `job.resume()` and `job.prioritize(value)` request durable transitions. A queued job may have `dependency_status='blocked'` and `blocked_reason`; retrying the prerequisite can clear it. Queue workers are configured separately; no HTTP service is needed for the local SDK.

## Public contract artifacts

Installed `researcher/schemas/{provider,campaign,request,response,experiment-result}-v1.json` are JSON Schema 2020-12. They document the strict authoring subset (legacy campaign configs may be arbitrary JSON; legacy unknown fields stay accepted). `validate_provider` and `inspect_campaign(strict=True)` additionally validate cross-file references, which a standalone schema cannot. `researcher.contracts` exports structural protocols and optional TypedDicts for evidence, metrics, trials, artifact references, events and director decisions. These are typing aids, not automatic runtime validation of all legacy graph payloads. Provider and campaign validation is runtime-enforced. New graph producers can call `validate_experiment_result(result)` for an explicit finite-number and shape check; old producers remain permissive. `schema("provider-v1")` (and the other exact schema names) returns the installed JSON Schema. `describe_capabilities(adapter)` reports missing methods by group; `require_capabilities(adapter, "prepare", "execute")` validates just the selected groups without requiring unrelated methods. `ProviderManifest`, `CampaignInfo`, `StepInfo`, `JournalInfo`, `RunContext` are frozen dataclasses; nested JSON state remains mutable caller-owned copies.

For framework extension work, use [providers](providers.md) for protocol and hook details. Create a minimal manifest with only required methods, write one offline fixture, run strict preflight, then run a complete campaign twice to prove resume and compatibility. The `recovery_policy: "reconcile"` field is recommended for new providers. Never assume successful preflight means a remote host, executable, dataset or model is ready; perform a separate cheap provider readiness check. The checkout graph supports [profile-scoped custom stages](providers.md#profile-scoped-custom-graph-stages-opt-in); arbitrary UI components remain deferred. Use the existing Explorer presentation contract.

The optional queue SDK also exposes `job.observe()`, a `JobObservation` from `researcher.execution.lifecycle`. Its normalized enum states are queued, blocked, running, cancelling, succeeded, failed, cancelled and unknown; `raw_status` retains the underlying status, and `reason` retains available failure/dependency text. This is additive: `job.state` and `job.status()` keep existing values and fields. The graph task runner uses the same observation model but continues to read its historic `status` field rather than domain-provided `state`. Normalized observation does not imply that every handle supports controls. The queue and graph runner adapters share the capability-aware submit/observe/report/cancel/recover interface; recover reattaches rather than replays. The queue exposes explicit resume for operator-approved replay. Legacy unverifiable handles remain observational, and an inline synchronous call has no independently controllable in-flight handle. Do not infer that an observation of unknown means it is safe to submit another job.

## Correlation and structured events

The dependency-free SDK emits additive version-1 JSON records on the
`researcher.events` Python logger. The CLI can opt into JSON lines on stderr
with `RESEARCHER_EVENTS=1 python -m researcher examples/mae.json --db TEMP.db`.
Stdout continues to contain the final result, and the v1 provider request,
response and journal state shapes remain unchanged.

Event fields: `event_version`, `operation`, `status`, UTC `timestamp`, optional
`duration_ms`, `error_type`, and the available correlation identifiers
`campaign_id`, `run_id`, `trial_id`, `stage`, `attempt_id`, `call_id`, `worker_id`.
Measurements are optional numeric observations such as input/output/total
tokens, worker free/total MiB, utilization percentage, attempts, and
pending/failed projections. Absent measurements are unknown, not zero.
Start/end/error records share the operation's correlation IDs; statuses
such as partial, retrying or unknown do not assert scientific success.

Provider subprocesses and queue commands receive the available IDs as
`RESEARCHER_CAMPAIGN_ID`, `RESEARCHER_RUN_ID`, `RESEARCHER_TRIAL_ID`,
`RESEARCHER_STAGE`, `RESEARCHER_ATTEMPT_ID`, `RESEARCHER_CALL_ID`,
`RESEARCHER_WORKER_ID`. Read them when present; they are observational,
not authorization or an idempotency substitute. Do not require them in a
v1 plugin. Remote provider accounting is unknown unless the provider
explicitly reports measurements (e.g. result.usage with nonnegative numeric
input_tokens/output_tokens/total_tokens). Existing provider stdout remains a
single response JSON document and diagnostics belong on stderr. Event
records do not serialize requests, resolved configs, credentials, or raw
exception messages. Application logs and durable queue/history/evidence
remain distinct; event logging does not guarantee delivery or remote worker
execution. SDK applications can subscribe with a standard logging handler
and use the structured `LogRecord.researcher_event` attribute.

See [tested Python environment](../constraints/README.md) for clean installs.

### Versioned reproducibility evidence

The dependency-free SDK exposes `schema("reproducibility-v1")`, `validate_manifest(manifest)`, `configuration_digest(config)`, `ReproducibilityMismatch`, and `journal_reproducibility(db)`. The last returns attempt rows (step, attempt_id, status, manifest, and per-result trial manifests with trial_index). Existing `run(campaign, db, *, limit=...)`, provider stdin/stdout v1 envelopes, returned campaign state and legacy evidence rows remain unchanged.

A manifest records v1 scope (campaign_step, graph_run, trial), separate run/attempt/step/trial correlation, redacted resolved configuration digest, Git commit and dirty state when locally available, provider manifest/declared version and explicit accessible controller entrypoint hashes, implementation code and actual script file hashes separately, dataset/model input references, evaluation protocol digest, declared seeds, cached observed controller dependency versions, Python/platform and CPU count, available lockfile/tested constraints hashes (a constraints file is not a lock/container lock), explicitly declared container/worker information and output artifact checksum declarations/local observations. Unknown information includes a reason. Remote worker source/hardware and declarations are not independently verified. A dirty Git tree is incomplete evidence; the commit and dirty flag do not hash every changed file. Local file hashing is bounded (64 MiB per reference, 32 explicit references/planned steps), checks file identity/metadata before and after reading, and never retrieves remote files. Unknown references, malformed URIs, absent source or oversized files remain unknown. Configuration values are not written to the manifest; common secret keys and URL userinfo/query values are excluded from the digest. It is intentionally not a full secret detector, and secret changes do not count as reproducibility input differences. Controller dependency metadata is cached per process; remote environment remains separately declared/unknown.

Input evidence is immutable around a provider effect; separate post-effect `resume_inputs`, `resume_configuration`, and `output_artifacts` observations establish the next resume baseline and identify inputs changed/produced during execution. A prior step may legitimately create a file consumed by a later planned step; the committed post-step observation is the next baseline, while unapproved changes between calls are detected. Per-step configured seeds are recorded; different planned sequential seeds are not an input mismatch, since the campaign digest already binds the plan. Dirty source, absent metadata, declarations and unknown remote worker data keep evidence incomplete rather than claim exact reproduction.

Campaign and graph profile opt-in field `reproducibility_policy: "strict"` rejects known changed or formerly known unavailable inputs before the next provider/stage effect. Default `"annotate"` records intentional variation/incomplete evidence while retaining legacy behavior. SDK campaign key rules remain unchanged (changed campaign/provider manifest config already rejected by v1). For intentional strict variation, use a fresh journal/run instead of relabeling existing evidence. Older journals lack historic manifests; later captures explicitly label legacy_incomplete. SDK records an attempt manifest under the existing fenced reservation before provider execution and atomically commits completed manifest and any trial manifests with the v1 evidence row. Failure/unknown/in-progress attempts remain inspectable; recovery rules are still those of the existing journal, not automatic replay. Historical reads return no fabricated past manifest.

Graph snapshots carry a protected `reproducibility_manifest` and parallel `trial_reproducibility` ledger: each entry is {index, identity_hash, observation_hash, manifest}. Provider experiment results and provider-owned fields remain unchanged; the separate framework ledger is bound by trial identity/index, not raw output payload mutation. Resume rechecks actual compiled invocation inputs before graph stages and scientific callback preflight; unknown/invalid manifest versions are rejected, legacy snapshots annotate incomplete. Canonical stored results can include additive `framework_reproducibility` without changing raw provider payload fingerprints or retroactively rewriting old canonical records. Known execution stages bind fresh trial evidence; later enrichments retain prior trial provenance by stable identity. Existing completed legacy trials are identified as historic input not captured; present-day observations are separate, not claimed as execution-time measurements. No UI redesign or provider contract change.

## AI extension authoring and contract preflight

Start with [extension authoring](extensibility/index.md). The dependency-free
installed SDK exposes a read-only command (or `python -m researcher.contract_cli`):

```bash
researcher-contract schema
researcher-contract schema view-v1
researcher-contract provider provider.json --require measure
researcher-contract campaign campaign.json
researcher-contract journal temporary.db --reproducibility
researcher-contract view view.json
```

Use `--capability queue` or other named capability groups for an entire hook
family; use repeated `--require` for individual declared methods. Journal state
is omitted unless `--state` is selected. Preflight checks declarations only,
not behavior. See the [presentation contract](extensibility/presentation.md)
for opt-in `validate_view` and `validate_presentation`. The JSON schemas describe
structural constraints; runtime checks also enforce unique series and files,
cross-field numeric bounds, and encoded size limits. Existing unversioned view
data is not retroactively strictly validated. A successful provider reply that
fails the opt-in view contract raises `ProviderOutputError` and leaves the
campaign reservation pending for reconciliation rather than replaying effects.

## Semantic UI SDK (optional, dependency-free)

The portable `researcher.presentation/1` declaration is distinct from both
the outer provider transport (`researcher/1`) and the legacy transient
`researcher/view/1` hints. Existing SDK calls, stored evidence and providers
are unchanged; native presentation is optional and read-only.

| Public API | Use |
|---|---|
| `SEMANTIC_PRESENTATION_API` | Supported presentation version |
| `semantic_catalog()`, `semantic_fixtures()` | Installed authoritative catalog and positive/negative fixtures |
| `schema("semantic-presentation-v1")` | Installed machine-readable schema |
| `negotiate_presentation(manifest)` | Select an explicitly advertised supported version or return None |
| `validate_semantic(document, resource_id=..., view=..., resource_kind=...)` | Strict validation; raises actionable `ContractError` |
| `compile_semantic(document, resource_id=..., view=..., resource_kind=...)` | Host-compatible tolerant compilation; never repairs scientific facts |
| `researcher.semantic_types.PresentationEnvelope` | Generated Python TypedDict; validation is still required |

```sh
researcher-contract provider provider.json --capability semantic_presentation
researcher-contract catalog
researcher-contract semantic-fixtures
researcher-contract schema semantic-presentation-v1
researcher-contract semantic overview.json --resource-id heldout-trial --view overview --resource-kind trial
```

Author extensions using only the installed SDK and
[semantic authoring guide](extensibility/semantic-presentation.md).
The [starter](../examples/extensions/semantic/README.md) demonstrates actual
subprocess compatibility, all four views, and a scoped artifact. Existing
legacy hints remain valid, and homogeneous-looking legacy metrics are not
automatically comparable. For a new semantic model or intent, follow the
[normative UX capability extension process](ux-engineering.md); never import
host internals or create plugin-specific frontend code.

## Read-only publications

See the [publication contract and operator guide](cortex-publications.md) for the dependency-free `researcher.publications` reader, versioned event schema, approved journal and scientific-state exports, and separate read-only HTTP service.
