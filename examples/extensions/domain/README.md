# Subprocess domain adapter and memory record hook

The independent provider implements four API methods: profile catalog,
profile declaration, deterministic experiment execution, and construction of a
domain-owned memory observation. Its `execute_experiment` and
`build_memory_records` methods receive **graph bridge** `params.args` values,
different from the standalone campaign's named `state` and `config`.

```sh
python examples/extensions/domain/check.py
python tools/check_profile.py examples/extensions/domain/domain_fixture.yaml \
  --require-method execute_experiment --require-method build_memory_records
```

The first check uses public SDK calls to exercise the real subprocess and
strict experiment-result validation. It also exercises the memory hook
without connecting to a database. The optional second command performs local
profile/manifest preflight from a graph checkout.

Run the optional graph fixture with **local-only** canonical evidence and
disposable local tracking:

```sh
scratch=$(mktemp -d)
export DEV_ROOT="$scratch/dev"
export MLFLOW_URI="sqlite:///$scratch/tracking.db"
export RESEARCHER_PROFILES="$PWD/examples/extensions/domain"
printf '1\n' | python main.py --profile domain_fixture \
  --direction "Deterministic fixture" --local-results-dir "$scratch/results"
cat "$scratch/results/results.jsonl"
```

The synthetic score is 0.75; it is clearly a fixture rather than a scientific
finding. The historical JSONL view remains the raw provider/result projection.
The canonical local SQLite record retains run/trial ownership and additive
framework reproducibility metadata; the controller checkpoint
`$DEV_ROOT/state/domain_fixture/after_store_results.json` exposes the parallel
trial ledger without modifying the historical provider result shape. There is
no evaluate/LLM stage and no live
MongoDB, Chroma, Neo4j, S3 or tracking service. The real memory hook is tested via
the first protocol check; the local-results mode deliberately does not write
remote memory projections. Never remove the local-results option merely to
test a provider: use explicitly approved disposable services for integration
tests of projection persistence.

The provider demonstrates a domain-owned stable observation ID scoped by
lineage, returning content and metadata rather than writing a shared database.
For memory or artifact backend implementation, see the
[storage boundary guide](../../../docs/extensibility/storage.md).
