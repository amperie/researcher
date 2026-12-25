# Stage 5 — authoring and verification gate

The normative [UX engineering specification](../ux-engineering.md) defines the
architecture and extension acceptance gate. This stage published the authoring
materials described in [the extension guide](../extensibility/semantic-presentation.md),
the public schema and catalog, generated types, SDK helpers, capability discovery,
the registered component grammar and standalone checker. Runtime dependencies
of the public SDK remain unchanged. Framework and extension AGENTS/CLAUDE
instructions reference the normative standard. The legacy wire protocol is
unchanged and semantic presentation remains optional.

## Independent clean-room AI-authoring exercise

A fresh agent was given only a separately copied public SDK wheel, published
SDK/provider and presentation documentation, schemas/catalog and starter.
It was not given framework implementation or internal application tests.
It authored a new air-quality calibration provider independently of the existing
transit and fixture providers: six paired synthetic PM2.5 observations, MAE
1.00 versus 5.00 µg/m³, stated same-sample protocol and limitations, a proposed
rather than executed next step, and a downloadable original evidence artifact.
The exact authored extension and its account of the exercise are checked in at
[`examples/extensions/semantic-cleanroom/`](../../examples/extensions/semantic-cleanroom/README.md).

Observed results: all four presentation views independently validated using
the installed SDK and standalone provider wire checker; old manifest without
semantic capability validated; wrong resource, artifact handle, unsupported
view and deliberate invalid declarations rejected. The resulting provider was
then configured in the disposable actual Researcher ASGI fixture and loaded in
Chromium via its unchanged manifest/wire subprocess. All four native views
rendered without fallback, source evidence opened, old workspace link remained
available, and no page errors or write requests occurred. This required no
custom frontend code, framework internals, or undocumented extension mechanism.

The exercise exposed three documentation/ergonomics defects: standalone checking
did not let the author assert the intended resource kind; the missing-reason
validation issue was too compressed; a release checklist implied a campaign is
mandatory for a read-only standalone study. The public CLI now accepts optional
`--resource-kind`, returns a field-specific missing reason, and documentation
explains the read-only case and CLI checks. Regression tests cover each changed
validation behavior. Rebuilt a clean wheel and installed it in a fresh venv;
standalone authoring and contract checks passed again against the copied extension.
This is evidence of the public interface's usability by an AI author, not a
claim that every possible scientific domain or future component is supported.

## Static/dynamic gates

The independent contract/engine reviews are recorded in
[stage 3 static review](03-static-engine-review.md) and
[stage 4 shell dynamic review](04-shell-dynamic-review.md). The final
[static](06-static-final-review.md) and [dynamic](06-dynamic-final-review.md)
reviews include public authoring/SDK boundaries and mutation safety. CI includes
generated type drift, TypeScript, compiled assets, dependency/registry boundary
tests, compiler tests, pinned Chromium browser matrix and standalone authoring
checks. See [final audit](06-final-audit.md) for full-suite and final gate results;
these are local executions, not claims that remote CI ran. Existing external
providers were not changed. No migration is required for legacy-only providers;
native capability is an optional additive path.
