# Build an extension without modifying Researcher

This is the starting point for an AI author in a separate provider repository.
The controller is a framework; your domain logic and own dependencies belong
to the provider. Choose the narrowest extension point below. Do not import
`core`, `web`, `navigator` or CLI internals from an external provider merely
to add a domain operation. Any in-process backend extension explicitly described
as a checkout/framework extension must follow its separate adapter contract.

| What you need | Extension point | Guide |
|---|---|---|
| Run an arbitrary domain operation or mix providers | v1 subprocess provider and SDK campaign | [Provider and campaign](provider.md) |
| Add a stage inside the optional graph | Profile-scoped stage declaration | [Graph stages](stage.md) |
| Supply a domain, research source, evaluation or supervisor | Profile catalog, adapter or declared provider capabilities | [Domain hooks](domain.md) |
| Execute on a controller, local worker, or SSH host | Job plan or queue provider | [Execution and queue](execution.md) |
| Store reusable evidence or large artifacts | Canonical record builders, projection and artifact adapters | [Memory and artifacts](storage.md) |
| Present rich domain results in the semantic workspace | Optional versioned `explorer.presentation`, registered semantic intents, evidence refs | [Semantic presentation](semantic-presentation.md) |
| Keep legacy Explorer views and historical journals readable | Declarative legacy evidence hints and explorer.* methods | [Legacy presentation](presentation.md) |

Use the installed base SDK without graph dependencies for external subprocess
providers. Use the checkout only for the graph application and framework-owned
backend implementations. The supported integration boundary is JSON, not shared
Python state. Do not infer that a method is available from a domain name; inspect
the declared capabilities. All extensions must work against disposable data
before using real providers or live stores.

## Required authoring sequence

1. Read this index and the relevant guide. Copy a minimal starter in
   `examples/extensions/` into your own directory; declare only methods used.
2. Document inputs, outputs, units, objective, failure modes, idempotency, timeout
   and ownership. Do not return undeclared graph state. Keep raw data out of
   presentation fields; use artifact IDs/handles.
3. Run the public contract CLI and Python preflight. No provider is executed by
   preflight. Separately run a minimal offline actual request.
4. Run a complete representative campaign in a temporary journal; resume it
   from an interrupted/partial run. Prove no duplicate effects after a completed
   resume, and deliberately break a capability, input or output to observe a
   useful error. Follow documented reconcile semantics after an ambiguous effect.
5. Run your provider's independent tests. Inspect its Explorer view with old
   records, empty values, long labels, missing artifacts, alternate units and
   at least one other provider.
6. Do not modify framework files as a workaround. If the required capability
   doesn't exist, request a reviewed additive framework contract change; do not
   ship a private import or arbitrary browser code.

The [compatibility policy](../compatibility.md) and [SDK reference](../sdk.md)
are normative. Versioned schemas can be read in installed package or inspected
with the contract CLI. Legacy providers are not retroactively forced to conform
to new strict opt-in contracts. New extensions should opt into explicit
reconciliation and strict contracts where appropriate.

The [normative UX engineering specification](../ux-engineering.md) governs all
UI extensions, including those written by AI. External providers may declare or
compose existing semantic intents without frontend code; legacy evidence hints
remain supported. A genuinely missing semantic concept requires the reviewed
framework capability extension procedure, not a provider-specific widget, DOM,
CSS, JavaScript, route, or network call. Validate the declaration and actual
subprocess protocol before integrating it into the host.
