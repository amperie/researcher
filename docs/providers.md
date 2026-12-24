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

Campaign results are shallow state patches. The journal commits a step only after success. _view applies to one step. Resume checks the campaign, manifest contents and provider location. Worker code and datasets are not hashed automatically. Pin them in the manifest or campaign. Concurrent calls use fenced step reservations and do not hold a database write lock while a provider runs. A crash, timeout or ambiguous post-response failure requires explicit reconciliation before replay; legacy manifests retain retry after reported provider failure. For new providers set `"recovery_policy":"reconcile"` to require reconciliation on any call failure. Use the stable `(campaign, step)` pair as application-level idempotency key; exactly-once external effects are not guaranteed. See [checkpoint and recovery semantics](refactor/02-durability.md). Put large values in an artifact store and return references.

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

Read [the SDK quickstart and contract reference](sdk.md). The installed `researcher/schemas/` directory defines v1 authoring request/response, manifest, and campaign syntax. `validate_provider(path, required_methods=...)` validates capabilities, `inspect_campaign(path, strict=True)` validates all references without execution. Validate before submitting a campaign. `Plugin.supports()` and `ProviderManifest.supports()` discover methods without launching a provider. Implement only the declared and necessary capabilities. Never edit the framework just to add a domain-specific operation; use a separate manifest and a campaign step. Keep `_view` transient and presentation-only; keep large objects out of wire state; store evidence in provider-owned keys, never alter checkpoint or lifecycle fields. A local adapter should return a patch, never mutate the input. Strictly separate computation (provider), orchestration (framework), and presentation data (Explorer). Existing extension UI contract is unchanged; arbitrary custom UI registration remains deferred.
