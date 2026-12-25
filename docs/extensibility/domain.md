# Domain/profile adapters and research hooks

A framework operator can register trusted external profile catalogs, research
sources and domain adapters with manifests. Your provider may use any runtime.
Do not import Researcher implementation modules in the subprocess.

| Capability | Input / result contract | Boundary |
|---|---|---|
| Profile catalog | `catalog` returns `{"profiles": [...]}`, `profile` receives config.name and returns profile | Stable profile ID, declared stages/capabilities |
| Research source | `collect(direction, profile, tool, state)` returns evidence records | Source provenance; no graph control |
| Research context/environment | `build_context(profile,state)`, `validate_environment(profile,state)` | Return data, readiness/errors, never a hidden startup mutation |
| Experiment | `prepare_experiment(profile,state)`, `execute_experiment(profile,state)` | Shallow state patch, explicit result fields, comparison direction/protocol, artifact refs |
| Supervision | `begin_loop`, `stage_override`, `enrich_profile`, `save_snapshot` | Recommendation separate from actual execution, declared stages only; no control-field injection |
| Memory | `build_memory_records(profile,state)` | Domain records and semantic projections, not a direct store write |
| Presentation | `explorer.runs`, `explorer.detail`, `explorer.artifact`, optional `explorer.devices` | Data-only; never own shell/navigation |

Graph bridge calls use the v1 request with positional arguments in
`params.args`, keyword arguments in `params.kwargs`, optional `params.config`
and `params.context`. The standalone campaign SDK instead passes named
`state`, `config`, `step` and `campaign`. Do not confuse them.
See the complete [method table](../providers.md) and
[public contracts](../sdk.md) for signatures, return types, and method discovery.
Each method is optional unless the selected workflow declares a need. Declare
only implemented methods. Use `describe_capabilities` and `require_capabilities`
to discover missing groups without executing domain code.

For existing Python/in-process adapters, the v1 legacy launcher remains
available. Run it in the provider environment and explicitly allow methods.
Do not extend an old adapter merely to bypass a missing framework hook.
Named metrics, evaluation objective (maximize/minimize/target), baselines,
split and provenance belong in an experiment result; missing data must be
reported instead of converted to success or invented numbers.
See experiment-result-v1 and `validate_experiment_result`.

## Runnable adapter, profile and hook

Start with [domain starter](../../examples/extensions/domain/README.md).
It demonstrates a real subprocess profile/experiment/memory hook with no
implementation imports. A local YAML profile is discovered by setting
`RESEARCHER_PROFILES` to one or more directories (joined by the OS path
separator), and an external catalog can be declared explicitly with
`RESEARCHER_PROVIDER=/absolute/provider.json`. The framework resolves local
YAML adapter manifests relative to that YAML; catalog-returned adapter paths
are resolved relative to the catalog manifest. Do not combine conflicting
profiles and assume discovery order will be scientific lineage.

Preflight a copied local profile without executing its provider:

```sh
python tools/check_profile.py examples/extensions/domain/domain_fixture.yaml \
  --require-method execute_experiment --require-method build_memory_records
```

This static check validates profile shape, pipeline extensions and declared
subprocess adapter methods. Use this checker, not domain-specific `main.py --preflight`, for a stage-only profile. It does not invoke catalog/collect, import legacy
adapter modules, validate real datasets, or assert service readiness. Run the
actual example protocol and a disposable graph run separately. A new research
source uses its declared collect capability and returns evidence/provenance
only; use a local deterministic fixture, invalid/missing response test, and
real-source read-only readiness checks where authorized. No new research
source catalog or third-party plugin is claimed by the fixture.
