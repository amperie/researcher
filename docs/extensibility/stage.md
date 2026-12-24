# Profile-scoped graph stage

This extension is for a Researcher graph profile, not the standalone SDK
campaign runner. The controller graph lives in a checkout with graph extras.
The provider can remain a separate executable with no framework imports.

Use a stable, lowercase, non-built-in stage ID. Put its declaration in the
profile and include the ID in the same `pipeline.steps` list.

```yaml
name: custom_domain
pipeline:
  steps: [domain_measure, domain_report]
  extensions:
    domain_measure:
      api: researcher/stage/1
      manifest: provider.json
      method: measure
      reads: [research_direction]
      outputs: [score]
      output_types: {score: number}
      config: {seed: 31}
    domain_report:
      api: researcher/stage/1
      manifest: provider.json
      method: report
      reads: [research_direction]
      after: [domain_measure]
      consumes: [domain_measure]
      outputs: [finding]
      output_types: {finding: string}
```

Paths resolve beside the local profile YAML or beside the catalog manifest when
the profile comes from a remote catalog. The provider receives
`params.state` containing declared keys only (plus named consumed extension
outputs under `extensions`), `params.config` and `params.context`. Return an
object of exactly the declared outputs, plus optional outputs if declared.
One stage cannot overwrite another stage's outputs or framework state: the
controller stores successful output under `state.extensions.<stage_id>`.
No UI, checkpoint, director or supervisor mutation is permitted from a
custom stage's output. Domain-specific scientific evidence is described in
the stage declaration rather than guessed from numbers.

The complete supported declaration, forward branch conditions, prerequisites,
timeout and explicit-no-effect retry envelope are described in
[custom stage contract](../providers.md#profile-scoped-custom-graph-stages-opt-in)
and installed `stage-v1` schema. Default route is the next declared stage.
Automatic retry after an exception, timeout or lost response is not supported.
A stage dependency is an earlier **successful** stage, not simply a key in
state. The SDK's generic `Plugin.call` is useful to unit-test the method,
but graph preflight additionally checks stage references and capabilities.
Use the normal graph entry point and a verified snapshot for actual run/resume.

`examples/extensions/stage/` includes a two-stage fixture and command line.

The starter [README](../../examples/extensions/stage/README.md) includes
actual profile preflight, run and explicit scoped snapshot resume commands.
Preflight failure precedes any provider execution. For authoring a new
stage, define valid/invalid output tests before adding it to a profile.
Keep state patches inside the declared namespace, avoid returning an entire
state snapshot, and exercise missing prerequisites, a wrong output type,
an undeclared field, a route that stops, and a timeout. Invalid declarations
are not fixed by editing the core stage registry.
