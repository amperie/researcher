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

CLI equivalent: `python -m researcher examples/mae.json --db example.db --limit 1`, then remove the limit to resume. `limit` is the maximum total committed steps, not a number of additional steps. `limit=0` performs validation and returns initial/existing evidence without calling a provider. Use `run` with the same manifest, campaign and location to resume. New or deliberately modified input uses a separate DB. Version and pin code and dataset inputs yourself: the v1 campaign digest does not automatically hash worker source or data.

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
