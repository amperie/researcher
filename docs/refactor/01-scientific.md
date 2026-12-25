# Phase 1 — Scientific correctness and job outcome

Public `researcher/1` packet, SDK signatures, queue state enum, stored history and existing UI source remain unchanged. New structured fields are additive.

## Metric contract

Set `evaluation.primary_metric` and preferably declare `evaluation.metric_definitions.<metric>` with `objective` (`maximize`, `minimize`, `target`), `unit` (nonempty string), and `target` (finite number, required for target objective). Example:

```yaml
evaluation:
  primary_metric: loss
  metric_definitions:
    loss:
      objective: minimize
      unit: nats
```

Explicit definitions accept only finite JSON numbers, never booleans. Legacy numeric strings are still accepted if finite. Legacy `evaluation.metric_direction` (`minimize`/`maximize`) works; known canonical loss/error and accuracy/AUC names have standard direction. Unknown legacy names maximize with a warning and published assumption. Stable tie-break: first input. Missing, failed, or malformed metric evidence is excluded, not scored as zero. No winner if no valid metrics or incompatible dataset, split, protocol, unit or seed. An explicit common `aggregation_group` denotes already-aggregated comparable values, not a request for the framework to aggregate raw runs. Conflicting top-level and provenance configuration metadata blocks ranking. `metric_comparison` records objective, unit, target, assumption, counts, and `ranked`/`no_valid_results`/`incomparable`. Model narrative is advisory. KG retains explicit legacy overrides; target thresholds are maximum absolute deviations. Existing `next_steps.min_parent_metric` remains an explicit lower bound, not an objective-dependent threshold.

## Lifecycle contract

`pipeline_outcome` is framework-owned, read-only to providers. It identifies actual last executed stage and `running`, `completed`, `partial`, or `stopped`, plus reason where applicable. Completion indicates stages returned usable outputs; not a guarantee of statistical significance. Failure histories retain original exception and no fictitious final-stage snapshots. A non-complete scientific loop uses the established `loop_failed` terminal callback with `pipeline_outcome` distinguishing partial vs early-stop. Explorer maps nonverified stages to existing blocked/failed vocabulary, without changing UI components. Queue reads keep `state=queued` for dependent jobs with additive `dependency_status` (`waiting`, `ready`, `blocked`) and `blocked_by`/`blocked_reason` when blocked. Parent resume recomputes readiness; cancellation does not automatically cancel descendants. Legacy `wait` keeps polling because a prerequisite can be retried; consumers can read `Job.status()` and use a finite timeout. No SQLite migration.

## Review and gate evidence

Initial characterization: six new tests failed at baseline. Focused suite after implementation: 58 passed. A first full attempt (323 passed) occurred while files were edited and therefore is not final coverage evidence. Independent static and dynamic review surfaced additional gaps: invalid and conflicting metadata, seed comparability, empty evaluation/validation, incomplete job evidence, historical nonfinite projection, KG direction/absence, provider callback consistency and director gates. Subsequent cases cover them. Dynamic review independently ran legacy MAE/RMSE subprocess campaigns and cancellation/retry/transitive dependency traces, verified byte-identical MAE resume. Real deployment/provider compatibility remains NOT VERIFIED (external environments absent). No historical data migration, no UI redesign; rollback by reverting this phase's commit.

Final phase suite: `.venv/bin/python -m coverage run -m pytest -q tests navigator` **346 passed**; `.venv/bin/python -m coverage report --skip-covered` **82.21%** (+0.39 percentage points over Phase 0). Both independent sweeps returned concrete defects; added regressions cover the identified high-priority cases. `git diff --check` passed. Remaining limitations: v1 clients decide whether to wait on recoverable blocked jobs; legacy explicitly authored hypothesis assessments remain recorded, not a replacement for deterministic metric selection; no real-provider assurance without deployed fixtures. Local gate passed; release gate remains open.
