# Legacy evidence hints for Explorer

This is the backward-compatible legacy data contract. Existing providers and
historical journals continue to work without modification in both workspaces.
For richer optional native presentation, use [semantic presentation v1](semantic-presentation.md)
under the [normative UX specification](../ux-engineering.md). Use only the
published data contracts. There is no custom JavaScript, HTML, DOM, route or widget
registration. The shell owns navigation, layout, state, artifact access and
status; a domain provider owns the data and presentation hints for its own
results. This is a functional boundary, not an authentication system.

### Campaign/provider evidence

Attach transient `_view` to a campaign state patch. For queue results return
the same presentation fields in the result. The existing Explorer supports
`title`, optional journal `profile`, `summary`, numeric `metrics`, optional positive `total`, `presentation`
and `files`. Opt into `view_contract: "researcher/view/1"` in a new provider
manifest and validate offline with `validate_view` or the public contract CLI.

```json
{
  "title":"Held-out evaluation",
  "summary":"The candidate lowers held-out error.",
  "metrics":{"baseline":0.82,"candidate":0.51},
  "presentation":{
    "phase":"evaluate","title":"Mean absolute error",
    "guide":"Lower is better. Both results use the same held-out split.",
    "unit":" MAE",
    "columns":{
      "baseline":{"label":"Baseline","description":"Constant predictor","series":"baseline_mae"},
      "candidate":{"label":"Candidate","description":"Fitted predictor","series":"candidate_mae"}
    }
  },
  "files":[{"name":"candidate","description":"Saved predictions","handle":"heldout_predictions"}]
}
```

Supported workflow phases: research, ideas, design, build, validate,
experiment, evaluate, director, other. The title/guide identify the metric
and comparison direction; unit is a literal suffix. Use a positive total
only for count metrics with a shared denominator, or format: ratio for
numbers between 0 and 1. Do not mix fractions and counts, or compare different
units in one trend. Stable column.series identifies comparable data across
steps; label describes the measure in the UI. trend: false excludes a
reference step. settings labels an optional raw settings disclosure.
The new strict validator bounds inline bytes, names and shape; return
opaque catalog handles for large evidence.

Files use name, optional description/kind and either inline value or an opaque
handle. Match metric key to file name for a clickable metric row. Use kind:
predictions for arrays of id/question/expected/generated/correct; ordinary
data is inspected as JSON. Keep missing/unverified values out of numeric
measurements and describe them explicitly. Use labels a researcher can read
without decoding raw JSON; concise outcome first, diagnostic evidence on
demand.

### Explorer extension methods

`RESEARCHER_EXPLORERS` configures trusted external manifest paths.
`explorer.runs(live)` returns runs and alerts. Run headers use id, title,
profile, kind, status and last ISO timestamp. IDs are stable, simple opaque
tokens and the framework namespaces providers; don't invent a route.
`explorer.detail(key)` returns title, profile and loops; each loop has title
and steps with stage, title, status, summary, state/output and the view fields
above. `explorer.artifact(key,handle)` resolves only a handle in that provider's
catalog for the selected run. `explorer.devices` optionally reports workers.
See [v1 explorer evidence](../providers.md#explorer-evidence) for exact
existing hooks. Unknown or unavailable records must return a useful error,
not fabricated evidence. Historical providers without view hints retain
the generic fallback. Strict validation is deliberately opt-in, not
retroactive schema rejection.

### Acceptance

Test two providers with identical raw metric names and distinct stable series.
Test old records, missing metrics, invalid shape, unknown handle, no artifact,
long label and responsive desktop/mobile layout. Use the repository browser
smoke and visual audit protocol; preflight alone does not prove UI usability.

Journal-only campaign runs can render inline file values. Opaque handles are
clickable only when the selected run has an Explorer provider implementing
`explorer.artifact`; the standalone journal does not register a resolver.
Keep large file references in scientific state or implement the Explorer
artifact method rather than assuming that a journal handle opens a file.
For an inline predictions array, include an id (string/integer) and boolean
correct per row; question, expected, generated/text are optional text or null.

A presentation column may also set `file` to an explicit matching file name
in the same view when the metric key and artifact name differ. New strict
views validate that reference. Metric and evidence keys beginning with an
underscore or resembling confidential fields may be filtered by the existing
Explorer projection; use descriptive public metric IDs. The outer shape of
opted-in `execution.result` and `explorer.detail` is checked as well. Direct
Explorer detail is the preferred public shape; legacy history and execution
projections remain supported, with basic shape and presentation checks.

For a disposable local integration check after authoring, launch from the
graph checkout with `RESEARCHER_EXPLORERS` pointing at trusted manifests and
`RESEARCHER_JOURNALS` at a temporary journal folder:
`python -m uvicorn web.app:app --host 127.0.0.1 --port 18193`.
This is a test-only launch, not a change to normal server configuration.
Inspect `GET /workspace/runs`, `GET /workspace/runs/{id}`, and
`GET /workspace/runs/{id}/artifacts/{handle}`; use the returned namespaced
run ID verbatim, not the raw provider ID. Open the same local address in the
browser for functional review. Handles must not be "." or ".."; they are
opaque catalog IDs, not path segments or filenames to resolve.

The graph's `DEV_ROOT` and the historical Explorer archive's configured file
mapping are separate compatibility mechanisms. For a fully isolated graph
history browser smoke, create a temporary HOME and write
`$HOME/.config/researcher/storage.json` with an absolute mapping from
`<checkout>/dev` to the disposable DEV_ROOT. This also redirects historical
job-file reads; do not change a real workstation's mapping for a test.
`tools/run_browser_smoke.py` demonstrates this isolation.
