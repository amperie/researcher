# Synthetic PM2.5 calibration — standalone Explorer provider

One recorded, read-only study; no execution capability, frontend implementation, network or external data. It speaks the existing `researcher/1` provider wire API and optionally `researcher.presentation/1`.

- Local resource: `pm25-calibration-holdout` (native resource kind: `study`).
- Exact scoped JSON artifact handle: `paired-pm25-readings`.
- Positive source revision: SHA-256 of the canonical fixture JSON (including its protocol and limitations).
- Input: six synthetic reference concentrations paired with the same six uncorrected and fixed-offset readings. The illustrative correction subtracts 5 µg/m³; no training or field sampling is represented. The fixture timestamp is a fixed synthetic record label.
- Primary output: mean absolute error (mean of absolute differences to each paired reference): 5.00 µg/m³ for the raw sensor baseline, 1.00 µg/m³ for the corrected candidate. Lower is better. The sample is not real-world evidence.
- Decision: **proposed**, not approved or executed — independently validate before deploying. No uncertainty interval or significance estimate is claimed.

## Check from a copied directory

Install the compatible public Researcher wheel into a clean Python 3.12+ virtual environment; activate it and run from this directory:

```sh
researcher-contract provider provider.json --capability semantic_presentation
researcher-contract catalog
researcher-contract schema semantic-presentation-v1
researcher-contract semantic-fixtures
for view in overview workflow evidence diagnostics; do
  researcher-contract semantic "fixtures/$view.json" --resource-id pm25-calibration-holdout --view "$view"
done
python check.py
```

The following commands must fail with a nonzero return code:

```sh
researcher-contract semantic fixtures/unsupported-intent.json --resource-id pm25-calibration-holdout --view overview
researcher-contract semantic fixtures/mismatched-resource.json --resource-id pm25-calibration-holdout --view overview
researcher-contract semantic fixtures/missing-measurement-reason.json --resource-id pm25-calibration-holdout --view overview
```

Run `python check.py --write-fixtures` after deliberate data/presenter changes, then rerun all checks. The checked-in fixtures must match the presenter and actual subprocess output. The test also verifies valid partial/unknown comparison, the legacy-only manifest path, scoped request errors and determinism. There is no campaign/journal resume test because this provider has no campaign execution or effects. For separate host testing, register this manifest via the documented trusted `RESEARCHER_EXPLORERS` configuration; no changes to the host are needed. Browser and application integration were not part of the independent author check.

## Capability boundaries

| Method | Input | Output |
|---|---|---|
| `explorer.runs` | boolean `live` | One archived study when false, no live records when true; empty alerts. |
| `explorer.detail` | exact local `key` | Legacy run detail with recorded evaluation, summary, metrics, limitations, and file handle. |
| `explorer.presentation` | exact local `key` and registered `view` | Deterministic native declaration. |
| `explorer.artifact` | exact `key` and exact `handle` | JSON fixture provenance, raw/corrected/reference concentrations and recalculable absolute errors. |

Unknown key, handle, method, parameters or view returns a `researcher/1` error document. A handle is an opaque catalog key, not a filename; arbitrary path reads are impossible. Each call is read-only, replayable without side effects, and bounded by the manifest's ten-second timeout. Legacy and native views both use the same source records.

## Files

- `fixture.json`: immutable synthetic source with protocol and limitations.
- `presenter.py`: pure mapping and arithmetic; no framework imports.
- `worker.py`: one UTF-8 JSON request and one response per process.
- `provider.json`: capability and timeout declarations.
- `fixtures/`: four strict-valid view declarations plus deliberate invalid cases.
- `check.py`: public SDK and actual subprocess checks.
- `AUTHORING_NOTES.md`: information architecture, clean-room observations, and actual verification outcomes.
