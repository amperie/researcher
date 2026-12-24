# Provider API v1

A campaign is a trusted JSON object with api set to researcher/1, a providers object mapping names to manifest paths, optional initial state, and an ordered steps array. Each step specifies provider, method and optional config. See [an example](../examples/mae.json). Methods can implement any domain operation. Mix providers across steps. Relative paths resolve from the declaring file.

A provider is an executable in its own environment. The SDK starts one process per request in the manifest directory without a shell. Replace the command with an absolute interpreter, compiled binary or local launcher to use a different runtime. The literal {python} selects the caller's interpreter. A manifest may specify a positive timeout in seconds, default 120. An explicit version field in your manifest can track changes to worker code.

```json
{"api":"researcher/1","command":["{python}","worker.py"],"methods":["evaluate","report"]}
```

Read one UTF-8 JSON document from stdin to EOF. Write a single JSON document to stdout. Send diagnostics to stderr. Return a nonzero exit code or a response with an error field on failure.

```json
{"api":"researcher/1","method":"evaluate","params":{"state":{},"config":{},"step":0,"campaign":"digest"}}
```

```json
{"api":"researcher/1","result":{"score":0.74,"_view":{"title":"Evaluation","metrics":{"score":0.74}}}}
```

Campaign results are shallow state patches. The journal commits a step only after success. _view applies to one step. Resume checks the campaign, manifest contents and provider location. Locally declared inputs and discoverable worker code are fingerprinted within bounded limits; remote workers and undeclared datasets remain unknown. Pin explicit inputs in the campaign and see the reproducibility guide in [SDK](sdk.md). Concurrent calls use fenced step reservations and do not hold a database write lock while a provider runs. A crash, timeout or ambiguous post-response failure requires explicit reconciliation before replay; legacy manifests retain retry after reported provider failure. For new providers set `"recovery_policy":"reconcile"` to require reconciliation on any call failure. Use the stable `(campaign, step)` pair as application-level idempotency key; exactly-once external effects are not guaranteed. See [checkpoint and recovery semantics](refactor/02-durability.md). Put large values in an artifact store and return references.


### Optional ownership of a one-shot provider process

For a new synchronous provider that must not leave same-process-group
children running, set `"process_lifecycle":"managed"` in its manifest
(in addition to `"recovery_policy":"reconcile"` if its effects need
reconciliation). The strict manifest schema accepts `legacy` or
`managed`; omission retains the historical `legacy` direct executable
behavior, including providers intentionally launching background work.

On POSIX with non-reaping child-exit observation, a managed direct call
uses a private process session, UTF-8 stdin-to-EOF and private temporary
stdout/stderr captures. It terminates any remaining owned-group children
before releasing the leader PID on normal completion, failure or timeout,
without changing the leader's exit code or the JSON response contract.
A timeout still means the external effect may be uncertain; it is not
safe replay permission. Do not use managed direct calls for long-lived
background work: submit it via a documented execution backend instead.

Managed queue guards and graph task bridges already own their workers'
groups. They pass an inherited ownership marker so a nested managed
provider stays in the outer group instead of creating a separate session;
the outer task is then responsible for process-group cleanup, not the
individual nested call. Preserve that inherited environment when launching
additional tools. Platforms without safe non-reaping group ownership retain
the legacy direct child-only behavior. Deliberately daemonized/new-session
descendants, forcible termination of the owning process itself, arbitrary
external child reaping, and non-POSIX process trees are not covered by this
group-cleanup guarantee. No production or remote execution is implied by
manifest preflight.

## Other interfaces

Use `Plugin(path).call(method, **params)` for arbitrary JSON calls. Only declared methods are callable. The optional graph uses `researcher.bridge.Remote` to encode method calls as params with args, kwargs, config and optional context.totalTokens. Each capability is optional unless a selected stage requires it.

| Group | Methods and results |
|---|---|
| Profiles | catalog returns an object with profiles, a list of IDs. profile receives config.name and returns a resolved profile with name, pipeline, llm and prompts. |
| Research | collect(direction, profile, tool, state) returns evidence records for tools named provider. build_context and validate_environment receive profile and state. |
| Graph | prepare_experiment and execute_experiment receive profile and state and return state patches. contract_test returns test source. |
| Supervision | begin_loop(profile,state), stage_override(stage,state,profile), enrich_profile(profile,state), save_snapshot(profile,state,stage,**flags). Return the initial state, optional replacement patch, enriched profile and updated scientific state respectively. |
| Queue | Set manifest in the queue config instead of adapter. execution.catalog returns task definitions. execution.plan(spec), execution.accepts(job,host,info), execution.command(job,info) and execution.result(job) return stages, eligibility, a command and results. |
| Explorer | RESEARCHER_EXPLORERS is a path list of trusted manifests. explorer.runs(live) returns runs and alerts. explorer.detail(key) returns a run. explorer.artifact(key,handle) returns JSON. explorer.devices optionally returns a list of workers. These calls receive named params directly. |

A YAML profile can set experiment_adapter to an object with manifest relative to the profile. Existing Python providers may use the optional legacy.py launcher in their own environment. Supply the absolute launcher path, module name and permitted method names as separate command arguments. The launcher imports the module only in the worker.

## Explorer evidence

Run headers include id, title, profile, kind, status and last (ISO timestamp). Use simple IDs containing letters, digits, dots, underscores or dashes. Detail includes title, profile and loops. Each loop has title and steps. Steps carry stage, title, status, summary, state, output, metrics and files. Use presentation.phase to select a workflow group, presentation.title and guide for context, unit for raw measurements, and columns keyed by metric with label, description and stable series ID. Set trend to false to exclude a reference step. A positive total renders metrics as fractions.

Files have name and either inline value or an opaque handle. Match a metric's key to a file name for a clickable row. Use kind predictions for arrays of id, question, expected, generated and correct. Other payloads use JSON inspection. Providers must validate handles against their own evidence catalog and never expose arbitrary paths.

## AI-authored extension checklist

Read [the SDK quickstart and contract reference](sdk.md). The installed `researcher/schemas/` directory defines v1 authoring request/response, manifest, and campaign syntax. `validate_provider(path, required_methods=...)` validates capabilities, `inspect_campaign(path, strict=True)` validates all references without execution. Validate before submitting a campaign. `Plugin.supports()` and `ProviderManifest.supports()` discover methods without launching a provider. Implement only the declared and necessary capabilities. Never edit the framework just to add a domain-specific operation; use a separate manifest and a campaign step. Keep `_view` transient and presentation-only; keep large objects out of wire state; store evidence in provider-owned keys, never alter checkpoint or lifecycle fields. A local adapter should return a patch, never mutate the input. Strictly separate computation (provider), orchestration (framework), and presentation data (Explorer). The existing extension UI contract is unchanged; optional native semantic presentation is additive. Arbitrary custom UI registration is unsupported. See [semantic presentation](extensibility/semantic-presentation.md) and the [normative UX specification](ux-engineering.md).

## Profile-scoped custom graph stages (opt-in)

Available from the checkout graph application, not the base campaign SDK. Keep existing built-in `pipeline.steps` as before. To add a domain operation without editing `STEP_REGISTRY`, add a declaration to the same profile, then reference its ID in `pipeline.steps`. Relative manifest paths in a local YAML profile resolve beside that profile. Relative paths returned from a remote profile catalog resolve beside its provider manifest on the graph host. Example:

```yaml
pipeline:
  steps: [research, domain_measure]
  extensions:
    domain_measure:
      api: researcher/stage/1
      manifest: provider.json
      method: measure
      reads: [research_direction, research_summary]
      after: [research]
      outputs: [score]
      optional_outputs: [report]
      output_types: {score: number, report: string}
      config: {seed: 42}
```

The declared method gets standard `researcher/1` envelope with `params.state` containing **only** the declared available keys, `params.config`, and `params.context` containing run ID, stage ID, and stable per-run/stage idempotency key. Return an object with exactly the required output keys and optionally declared optional keys; all results are stored under `state.extensions.<stage_id>`. There is no direct update of core state, global registry, UI, lifecycle or lineage. Other custom stages may declare `consumes: [domain_measure]` to receive the named earlier extension outputs under `params.state.extensions`. `after` and `consumes` must reference earlier stages in the same configured linear list; duplicate identifiers, built-in replacements, invalid references, unknown declaration fields, missing methods, reserved reads, missing inputs and undeclared output keys fail explicitly. Use `output_types` to constrain top-level output JSON types. Provider-owned nested JSON is not further constrained by this registration API. Timeouts default to the provider manifest. Optional declarations below allow a bounded explicit-no-effect retry and forward-only transition; no timeout/exception retry or arbitrary conditional edges. Reconcile external effects before deliberately starting a new logical run. Existing built-in route names remain; framework-owned retry budgets prevent a supervisor from renewing its own retry counter. The supervisor cannot bypass custom stage output ownership with a legacy override. A scientific profile must explicitly set `pipeline.custom_stage_supervision: true` to declare that its supervisor supports these stage IDs. Prerequisites require a successfully completed stage in the current graph or a verified resumed checkpoint; supplying extension data alone is not completion. Use the CLI verified checkpoint loader for resumption. Direct internal graph invocation is a trusted application interface: callers must not inject framework-owned checkpoint or completion metadata.

Custom stages create a verified `runs/<run_id>/after_run_start.json` before provider invocation. For failure recovery, pass that or a verified predecessor checkpoint to the existing explicit `--resume-snapshot` option with the appropriate `--start-node`. Each stage journals its result in `runs/<origin_run_id>/extension_journals/<stage_id>.db` and retains the origin across resumptions. Same-input committed results are reused; changed inputs or ambiguous effects require reconciliation. Do not start a fresh logical run as a substitute for recovery. Inspect uncertain journal reservations using the SDK journal inspection helpers; reconcile outcomes explicitly. A custom provider receives a stable idempotency key but must implement idempotency for external effects; the framework cannot guarantee exactly-once remote effects.

Discover declaration syntax via `researcher.schema("stage-v1")`. `main.py --profile NAME --list-nodes` lists validated profile stages. Main graph invocation runs them like built-ins. The standalone `run_node.py` manual harness continues to address built-in nodes only. The compatibility adapter renders existing record/state evidence; external stage authors may use the documented evidence hints, and Explorer providers may optionally declare native semantic presentations. No provider-specific frontend component API is supported.

### Optional stage policy and deterministic guards

The versioned `researcher/stage/1` declaration accepts four additive policy fields. Omitting all four retains the original stage invocation context, exact result shape and legacy journal digest. The following example requires a provider manifest declaring `measure` and `timeout >= 10`.

```yaml
pipeline:
  steps: [domain_measure, optional_analysis, finalize]
  extensions:
    domain_measure:
      api: researcher/stage/1
      manifest: provider.json
      method: measure
      outputs: [score, ready]
      output_types: {score: number, ready: boolean}
      timeout: 10
      retry: {max_attempts: 3, on: explicit_no_effect}
      transition: {on: ready, when_true: finalize, when_false: "$next"}
      evidence:
        score: {kind: metric, description: Held-out error, unit: MAE, objective: minimize}
    # optional_analysis and finalize require their own valid declarations.
    # finalize may consume domain_measure, but it cannot require optional_analysis
    # because the true branch skips optional_analysis.
```

- `transition` requires one **required boolean** output declared in `output_types`. Each target is the linear successor (`$next`), an explicit later stage, or `$end` (intentional stopped pipeline, not scientific success). Named branches may skip custom stages but not built-in stages/scientific gates. The registry rejects backward targets/cycles, unknown/unreachable routes and any continuation path that can omit a declared `after` or `consumes` prerequisite. An explicit verified resume may replay the branch or its actual successor; it cannot jump past a selected stop/route or a branch whose supervisor checkpoint was incomplete. An explicit run-start or producer checkpoint can recover committed evidence after graph persistence fails. Unrestricted cyclic graph plugins remain intentionally unsupported; only bounded retry loops are provided.
- `timeout` is a positive integer per-invocation deadline, capped by the provider manifest deadline. No automatic retry on subprocess timeout, exit, malformed reply, ambiguous effects, or validation failure.
- `retry` is explicitly opt-in; `max_attempts` is a total attempt count 1..5, `on` must be `explicit_no_effect`. Only an exact successful provider result (below) can request a retry. This is the **trusted provider's assertion** that no externally visible state change occurred, not a framework proof; providers must still implement idempotent behavior. With retry configured, context additionally contains `attempt` (one-based) and `max_attempts`. The existing idempotency key remains stable. Every attempt shares the same fenced reservation and inputs; crash or loss of reply requires operator reconciliation. Exhaustion commits an explicit terminal report, and repeated resume never renews that budget. Explicit reconciliation of an interrupted reservation remains an operator decision, not automatic replay. No retry is enabled by default.
  ```json
  {"api":"researcher/1","result":{"_stage_retry":{"no_effect":true,"reason":"Worker did not dispatch"}}}
  ```
- `evidence` is keyed by declared outputs. Kind is metric/artifact/summary/data; description required. Metric outputs require integer/number types; optional unit and maximize/minimize objective. Artifact output type is object/string; summary is string. Evidence metadata describes the output and does not certify metric computation, artifact existence, or arbitrary nested schemas. Returned measurements stay in `state.extensions.<stage>`. The framework records attempts/retry reasons/evidence metadata/selected route separately in `state.extension_metadata.<stage>` for opted-in policies. The metadata is framework-owned, not a writable extension output. Existing UI is unchanged; no new renderer contract implied.
- New policy-enabled journals include the policy in their identity and store an execution report with terminal outcome and attempts, rather than just the output dictionary. Existing policy-free v1 journals keep their old format and digest. Policy changes require new logical runs (or explicit recovery reconciliation where applicable); same policy/input resumes recover committed output. Checkpoint verification rejects malformed extension metadata or stage-visit counts.
- Built-in planning remains capped at three visits and implementation recovery at two visits (one retry), with protected framework visit counts. Supervisor/provider proposals cannot reset these counters; recommendations vs actual policy action are recorded separately in stage outcome. A stopped graph cannot trigger top-level iteration continuation. The director rejects followups whose configured entry stage is absent. Existing built-in routing and normal SDK paths remain in place, and no UI redesign was performed. Deliberately changed raw legacy provider state is still a trusted local interface; no new security boundary implied.

### Graph task runner controls

Managed detached local/Ray tasks keep the original job status/result/log paths
and add a durable `runner-control.json` with an immutable request digest and
attempt identity. Submitting the same request to the same directory reattaches;
a different request needs a fresh directory. Use the task facade's
`observe`, `report`, `cancel` and `recover` operations according to its
capabilities. A pre-existing unmanaged handle remains readable; it cannot be
safely cancelled by reconstructing a PID. A local supervisor controls its own
process group, including cancellation and timeouts on Linux. Deliberately
daemonized/new-session descendants and non-POSIX process trees are not
guaranteed. A killed or unverifiable owner yields unknown, not permission to
replay. Managed Ray attempts use actor-owned monotonic revisions, no automatic
task retries, and safe reattachment only when the matching actor survives.
Existing v1 actor records remain observational; live Ray and SSH must be
verified in the deployment. Synchronous execution is caller-owned; explicit
synchronous submissions fence their attempt, and a changed request receives
a separate result generation rather than overwriting an earlier result.

For new provider authoring, see the [extension guides](extensibility/index.md)
and opt-in [view validation](extensibility/presentation.md). A manifest with
`"view_contract":"researcher/view/1"` enables strict checks on returned
`_view`, queue result presentation, and direct Explorer step views; historical
manifests without that field keep their permissive v1 behavior.

## Optional native semantic Explorer presentation

No migration is required for existing providers. Retain all legacy methods,
resource IDs, response shapes and the outer `researcher/1` wire protocol.
The optional manifest capability is additive:

```json
{
  "api": "researcher/1",
  "command": ["{python}", "worker.py"],
  "methods": ["explorer.runs", "explorer.detail", "explorer.artifact", "explorer.presentation"],
  "presentation_versions": ["researcher.presentation/1"]
}
```

`explorer.presentation(key, view)` receives the provider-local resource key
and one view from overview, workflow, evidence, diagnostics. Return a pure
`researcher.presentation/1` declaration with exact resource identity and
declared evidence; no mutation, execution, model call, custom DOM or arbitrary
URL. Host capability discovery negotiates explicitly declared versions.
Malformed native sections fail locally; unsupported native roots fall back to
existing detail when available. Host scope, not a provider declaration, controls
all actions and artifact retrieval.

Read the [semantic authoring guide](extensibility/semantic-presentation.md),
[component catalog](../researcher/semantic-catalog-v1.json),
[versioned schema](../researcher/schemas/semantic-presentation-v1.json),
and use the [standalone semantic starter](../examples/extensions/semantic/README.md).
No plugin can register its own renderer outside the normative extension process.
