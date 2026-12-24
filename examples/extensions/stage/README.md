# Typed profile-scoped stages

First run a dependency-free protocol check:

```sh
python examples/extensions/stage/check.py
```

For the actual graph lifecycle, use the graph checkout and graph extras.
From the repository root:

```sh
python tools/check_profile.py examples/extensions/stage/stage_fixture.yaml
scratch=$(mktemp -d)
export DEV_ROOT="$scratch/dev"
export RESEARCHER_PROFILES="$PWD/examples/extensions/stage"
printf '1\n' | python main.py --profile stage_fixture \
  --direction "Deterministic fixture" --local-results-dir "$scratch/results"
find "$DEV_ROOT/state/stage_fixture/runs" -name after_domain_report.json
```

The CLI prompts for run mode; `1` selects a single run. The fixture has no
LLM or network calls. It declares exactly two stage methods. The first stage
returns a numeric score; the second consumes only the earlier declared
extension output and reports a finding. Neither writes graph-owned state.

Resume from the exact scoped stage snapshot (not an ambiguous alias):

```sh
snapshot=$(find "$DEV_ROOT/state/stage_fixture/runs" -name after_domain_measure.json -print -quit)
printf '1\n' | python main.py --profile stage_fixture \
  --start-node domain_report --resume-snapshot "$snapshot" \
  --local-results-dir "$scratch/results"
```

Inspect the two run-scoped `after_domain_report.json` files. The
`extensions.domain_measure` and `extensions.domain_report` data match; the
new run records the earlier checkpoint origin. The old snapshot is unchanged.

In a disposable copy of the profile and manifest, replace `method: report`
with an undeclared method. `tools/check_profile.py` must reject it before
executing the worker. To learn optional branches, bounded retries and
declared evidence, follow the [stage guide](../../../docs/extensibility/stage.md).
