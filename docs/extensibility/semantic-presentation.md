# Native semantic presentation (v1)

**Normative architecture:** [AI-first UX engineering](../ux-engineering.md). Use the exact published schema and catalog, not examples from memory. The independent semantic contract is `researcher.presentation/1`. The provider subprocess transport remains `researcher/1`. An old execution, queue, graph, SDK journal, or Explorer provider does **not** have to implement this capability. Existing `_view` and `researcher/view/1` evidence remain supported; see [legacy evidence hints](presentation.md).

## Start here (AI author checklist)

1. Copy [the standalone semantic provider starter](../../examples/extensions/semantic/README.md) into your own provider repository. Use only its public wire interface, SDK and schemas. Do not import `web`, `core`, runner internals or renderer implementation. Keep your existing provider methods and stored results unchanged.
2. Explain the question, result, units, direction, scope and evidence in a short information-architecture worksheet. Choose **existing** model/intent pairs in the catalog. Use a pure presenter reading existing facts; no expensive evaluation, mutation, LLM call or unrelated source lookup to construct a view.
3. Author and validate an example JSON declaration. Implement the optional manifest method only after the fixtures pass. Run the offline and real subprocess checks below. If no existing intent communicates the evidence accurately, stop and propose a reusable framework capability using §7 of the normative specification. Never invent an intent, model, component, property, URL, action or custom frontend script.

## Offline discovery and validation

Install only the public SDK (`pip install -e .` from the SDK checkout, or the compatible wheel). No mandatory graph, web, validation, or Node dependency is added to the SDK. All commands are read-only and work without making provider requests:

```sh
researcher-contract schema semantic-presentation-v1
researcher-contract catalog
researcher-contract semantic-fixtures
researcher-contract provider path/to/provider.json --capability semantic_presentation
researcher-contract semantic path/to/overview.json --resource-id heldout-trial --view overview
```

Use the schema JSON (`researcher/schemas/semantic-presentation-v1.json`), catalog (`researcher/semantic-catalog-v1.json`), valid all-component and negative mutation fixtures (`researcher/semantic-fixtures-v1.json`) as the exact authoring surface. Catalog entries specify each supported intent, model schema ref, required fields, options, fallback and accessibility/responsive/event requirements. The generated `researcher/semantic_types.py` provides typed Python declarations (`PresentationEnvelope`, `SemanticModel`, and individual model TypedDicts); TypeScript shapes are generated at `ui/contracts/generated.ts`. Types do not replace runtime validation. Do not edit generated files.

```python
from researcher import (validate_semantic, semantic_catalog,
                        negotiate_presentation, validate_provider)
from researcher.semantic_types import PresentationEnvelope

manifest = validate_provider("provider.json")
assert negotiate_presentation(manifest) == "researcher.presentation/1"

def validate_fixture(document: PresentationEnvelope) -> None:
    validate_semantic(document, resource_id="heldout-trial", view="overview")
```

`validate_semantic(document, resource_id=..., view=..., resource_kind=...)` returns the input unchanged or raises `ContractError` with JSON pointer and remediation. It validates structure, bounded finite data, references, semantic consistency and request identity; it cannot establish whether a scientific claim is true. `compile_semantic` is the tolerant boundary: it returns `presentation` (strict-valid or null), `issues` (path/message), `unavailable_sections` (id/reason), and `fallback` for host use. Fix invalid sections in the provider; do not treat tolerant rendering as a passing authoring test. Provider/resource/view are supplied at the host boundary and should be recorded when reporting errors. Do not put credentials or production data in validation fixtures.

## Optional manifest and wire negotiation

Add **both** the method and explicit supported version list. Other existing manifest fields and methods are unchanged:

```json
{
  "api": "researcher/1",
  "command": ["{python}", "worker.py"],
  "methods": ["explorer.runs", "explorer.detail", "explorer.artifact", "explorer.presentation"],
  "presentation_versions": ["researcher.presentation/1"],
  "timeout": 10
}
```

The host chooses the highest common explicitly advertised major; currently it supports only version 1. Missing/invalid/future-only declarations do not trigger the method. Strict manifest preflight rejects malformed version lists or missing method/version counterpart; permissive runtime retains unrelated legacy methods. The old host can ignore this optional field. Never gate legacy reads or execution on native presentation support. The v1 method receives exactly the original local key and one of `overview`, `workflow`, `evidence`, `diagnostics`:

```json
{"api":"researcher/1","method":"explorer.presentation","params":{"key":"heldout-trial","view":"overview"}}
```

Return exactly the existing outer result envelope, with the new semantic document as `result`. The document resource ID is the **original local key**, not a host prefix, title or another provider's key. The host owns globally scoped provider/resource IDs. `resource.revision` identifies the immutable source revision; changes to observations should change the revision. Use stable model/section/metric/series/reference IDs, not display labels or positions. For an explicitly selected historical step the host retains legacy detail projection rather than pretending a whole-resource native view describes that step.

A declaration comprises bounded typed `models`, referential `sections` (intent, model_ref, priority, disclosure, approved options), `actions` (possibly empty), and state plus a reason where required. `extensions` permits namespaced nonrenderable metadata only; it is not a free-form UI model. Unknown top-level or model fields fail. See the complete [synthetic overview](../../examples/extensions/semantic/overview.json) and its pure mapper. All examples are synthetic, not real experimental findings.

## Model meaning and safe composition

- Distinguish observed/verified/proposed/supported/contradicted/inconclusive claims. Preserve scope, uncertainty/limitations, evidence, and authorship when actually known. A proposed director decision is not an executed action; a successful job is not scientific proof.
- For a metric: stable metric ID, label, explicit unit or null, numeric format, objective/direction, finite value or null with `missing_reason`. `fraction` stores 0–1, displayed once as a percentage; `percent` stores an already-scaled numeric percent (do not multiply again). `count` can optionally include a positive `denominator` (expose count and proportional interpretation); `decimal` and `integer` are not percentages. Display precision is not comparison precision. `target` requires a target or range. Never invent missing data, unit, direction, baseline, denominator, significance or confidence.
- A comparable metric needs a measured value, measured baseline, known unit, `comparison.status: comparable`, `protocol_id`, and `scope`. Include sample size, explicit aggregation, interval and method when known. For unknown/incompatible data, state the reason and retain separate values. Do not create a winner by scoring heterogeneous values. A table row must supply each column, including explicit missing cells. Series need a labeled ordered axis and stable series IDs; preserve gaps and explicitly mark reference series. Graph edges must reference existing nodes; matrices must match labeled dimensions. A timeline distinguishes observed history from plans.
- `evidence_list` and `artifact_list` contain opaque reference IDs and optional handles (one safe segment); no paths, arbitrary URLs, HTML or per-provider UI code. Use the existing `explorer.artifact(key, handle)` service. References must point to declared resources/evidence in the same declaration. An unavailable/missing artifact has a reason; don't point to a different resource or guess a filename. Large data belongs behind a scoped handle rather than in the declaration. Diagnostic JSON is inert and bounded; not a UI template or an action source.
- Provider-declared actions are suggestions of **existing host capabilities**, not executable instructions. Action kind and typed resource/target/input references must be registered. A provider cannot grant write authority; the host constrains its suggestions, revalidates resource/action scope and uses existing application services with required confirmation. Unsupported actions are disabled. No callback, JavaScript, fetch URL, command, script, autonomous experiment launch or arbitrary write can be introduced by declarations.
- Resource and section state is independent of lifecycle, and missing is not successful. A bad optional section is omitted with a local diagnostic; invalid root version/identity falls back to original evidence only when it actually exists. Unknown capability, unavailable provider, and missing legacy evidence remain explicit. The host preserves the exact legacy routes and separate resource scopes.

## Starter, regression and capability extensions

The [starter](../../examples/extensions/semantic) has functions for the four public views, a manifest, example JSON and an actual subprocess check. `python examples/extensions/semantic/check.py` asserts old detail and artifact reads, native negotiation and valid results for every view. New plugins should add their own positive, malformed, missing, incompatible/unknown comparator, and old-provider regression fixtures. Ensure identical inputs produce identical declarations. A dependency-free SDK test is not proof of actual browser usability; run the host fixture/browser matrix documented in the application verification guide before promoting a new integration.

Routine authoring: **declare or compose**, never frontend implementation. A genuinely new component requires the approved extension process in the normative specification (semantic schema and generated types, catalog and fixtures, trusted renderer registration, accessibility, responsive behavior, deterministic fallback and independent tests). Neither a new domain nor a different metric label justifies creating a component. Do not bypass the existing storage, runner, provider or SDK boundaries.

## Host relationship and editing semantics

The host can expose explicit existing relationships from legacy captured data:
a `record_links` candidate is the exact saved-record ID and profile from
original detail. A candidate is not write authority; the shell verifies it
against independently listed records and does not infer identities by title.
Relationships preserve same-namespace IDs or explicit archive links, and
distinguish reviewed external measurements from proof that a particular
implementation ran. No new provider-side relationship or management fields
are required.

Saved-record handoffs, proposal seeds, archive Ask, and system maintenance are
framework-owned UI workflows using existing application REST endpoints. Their
typed management interface is intentionally not in the portable presentation
catalog. A provider cannot initiate those operations by declaring a semantic
action, and opening a presentation never invokes them. Only explicit,
resource-bound user actions reach those existing services.

### Authoring clarifications from the independent SDK exercise

The legacy list's `kind` is a display/category label (e.g. `Study`); it is not
an exact enum mapping to native `resource.kind`. Select the catalog/schema's
semantic resource kind that describes the requested object, e.g. `study`
for a study or `trial` for a trial within one. Preserve the exact local key
and requested view. The host checks those exact identities and validates the
native kind against the schema without inferring kind from legacy labels.
You can assert your expected kind offline with
`researcher-contract semantic overview.json --resource-id heldout-trial --view overview --resource-kind trial`.

A read-only Explorer provider needs no campaign or run/resume checks when it
does not implement execution methods; exercise discovery, legacy and native
actual subprocess requests, deterministic results, every declared view,
scoped artifact retrieval and malformed/unsupported paths instead. Do not add
unneeded capabilities merely to satisfy a campaign-oriented checklist.
For a null metric value, provide a meaningful `missing_reason`; for a measured
number, omit it. Errors point to that field with the applicable remediation.

The independent [PM2.5 clean-room example](../../examples/extensions/semantic-cleanroom/README.md)
illustrates this process using only published SDK materials. The host integration
test is application-owned, not another required plugin-specific UI module.
