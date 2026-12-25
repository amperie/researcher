# AI-first UX engineering and declarative presentation architecture

**Status:** normative design specification for the upcoming UI refactor, not a claim that the engine or its tests already exist.
**Scope:** reusable across plugin-based research, experiment tracking, quantitative analysis, agent orchestration, reliability monitoring, and device management applications.
**Researcher integration baseline:** published main at a009cdc6956df2b4bb3176f176fa9fb4fa606a4a. Re-inventory the actual implementation checkout before work, especially if the backend refactoring branch differs. This document complements the compatibility-first architecture work; it does not authorize another backend rewrite.

## 1. Mission

The objective is to help people understand, decide and act, not to expose everything a system stores. A UI can be technically functional and still fail if it requires users to reconstruct meaning from internal objects, ids, metrics, logs or database schemas. The application must remain coherent as independent AI agents generate many extensions over time.

The application owns the user experience. Domain plugins own domain knowledge and the interpretation of their evidence. A deterministic presentation engine owns rendering. AI authors declare intent, semantics and supported interactions; they do not program a bespoke UI for each plugin. Independent critics and executable checks enforce the boundary.

The architecture is intentionally AI-first: explicit contracts, small composable abstractions, locally discoverable documentation, stable names, standard formats, constrained generation, deterministic behavior, actionable failures, reproducible fixtures and mechanically enforced boundaries. Avoid deeply nested inheritance, hidden globals, dynamic import magic, loosely typed catch-all dictionaries, undocumented naming conventions and incidental coupling. Composition over inheritance; small capability interfaces over multifunctional base classes. Do not mistake the number of abstractions, components or lines of code for quality.

Aim for 80–90% of routine extensions requiring **zero custom frontend code**; measure this, do not force unsuitable data into a component just to meet the target. No human should need to edit generated plugin UI source by hand. Humans still use the product; AI-based usability evaluations are proxies, not a substitute for actual human feedback.

### Normative language

MUST/MUST NOT are merge gates; SHOULD is a default requiring a documented exception; MAY is optional. The application-specific UX brief may tighten these rules, not silently bypass them. Requirements that describe new symbols, paths, commands and APIs are implementation targets; do not claim they exist until implemented and checked. If a published contract differs from a suggestion here, preserve the published interface and document the additive solution.

## 2. Design before code: product and UX process

For every new view or major change, progress through five stages:

1. Product design: who uses this screen, what question or decision it serves, most frequent tasks, failure cost and constraints. Identify the one primary outcome.
2. Information architecture: classify each available datum as essential, contextual, advanced or diagnostic; remove redundant elements and map the user's mental model. Design navigation around goals and entities, not service or database names.
3. UX design: propose at least three materially different approaches for significant changes. Compare task steps, cognitive load, extensibility, accessibility and failure modes. Choose one with rationale. Use wireframes populated with realistic, sanitized domain data; include mobile and failure states.
4. Visual design: apply approved design tokens and component patterns; show hierarchy, spacing, typography, responsive layout and interaction states. Reference qualities of well-designed products (e.g., efficient work tracking, quantitative comparison, simple grouped settings), not their proprietary exact interfaces. Do not adopt a new design system ad hoc.
5. Implementation: consume approved specification and contracts. Test actual running software before changing defaults or declaring completion.

At each gate save the artifact, rationale, open questions, acceptance cases and decision (approved/revise/block). For delegated, routine decisions the design reviewer may approve by evidence; record assumptions and decisions. Seek owner approval for material workflow, product, behavior, compatibility or irreversible changes outside authorization. Never fabricate approval. A minor additive data mapping using an approved component can take an abbreviated path with a documented task and fixture.

### Information architecture template (required for each screen/view)

| Field | Author must specify |
| --- | --- |
| View ID and resource kind | Stable route/slot, owning application and supported entity |
| User and job-to-be-done | What the user is trying to accomplish, not the database object |
| Primary question | One sentence; what should be understandable at a glance? |
| Primary action | One dominant action if actionable; no action required for read-only evidence |
| Essential information | Human-facing labels, units, comparison and provenance |
| Contextual information | What qualifies the conclusion? |
| Advanced/diagnostic | What belongs behind disclosure, evidence inspector or export? |
| Entry/exit/navigation | Deep link, back behavior, related resources and preservation of selection |
| Data contract | Model types, required fields, stable refs, state owner and missing-data semantics |
| Failure cases | Empty/loading/stale/partial/unavailable/invalid/error and recovery |
| Responsive/a11y | Reading and focus order, mobile actions, text alternatives, keyboard |
| User acceptance | Concrete task, completion criteria and evidence expected |

Create a table per view: datum / user question / source / transform / priority / component intent / disclosure / missing behavior. Eliminate data that answers no user question; preserve it in authorized evidence access if it is diagnostically useful.

### Design principles

- Outcome first, evidence second, raw records third. A summary must retain material qualifications, uncertainty and source links. Don't replace a precise value or scientific caveat with an overconfident generated conclusion.
- Navigation is stable across providers. Use consistent human terms for entities and actions. IDs, implementation class names, JSON fields, paths and timestamps without meaning are diagnostics. Use timestamps and precise identities where they matter to reproducibility.
- Progressive disclosure: the first layer communicates status, objective, meaningful result, decision and intervention; the second expands comparison, rationale and evidence; the third exposes configuration, full records, code, logs and artifacts. Preserve discoverability, deep links, browser back, keyboard operation and export. Do not hide crucial failures, prerequisites or uncertainty.
- Interpret data; aggregate only with explicit denominator, time window and method. Compare against a meaningful baseline or target; show units and direction of improvement. Do not manufacture trends or scores. Prefer a useful table to a misleading graph.
- Remove decorative number badges, redundant headings, unnecessary cards, nested borders, duplicate controls and generic dashboards that simply count records. Use information density appropriate to the task; not everything needs a card.
- Keep one dominant action per view where practical. Label actions by consequence. Provide clear defaults, advanced settings on demand, reversible operations where supported, progress and outcome, and explicit confirmation for destructive operations already supported by the application. Never convert a recommendation into an automatically executed action.
- Use established interaction patterns, restrained typography and colors, a central type/spacing/icon/token system; semantic color must have text/icon equivalents. No bespoke styles per plugin for routine content.
- Make frequent tasks short without sacrificing scientific context: orient at a glance, meaningful primary action immediately recognizable, commonly one to three interactions from the relevant starting view. Treat these as design targets, not a reason to remove necessary checks.
- Design with realistic data: long titles, thousands of observations, many providers, sparse and incomplete histories, competing metrics, delayed responses and different screen widths. Avoid horizontally scrolling entire pages or forcing desktop tables onto phones.
- No misleading confidence, false success, invented explanations or inferred historical data. Show observed/derived/proposed/verified/inconclusive distinctly. Record AI-generated interpretations as such when relevant, with evidence; never require an LLM at render time.
- Maintain feature parity and a predictable mental model as the backend or component catalog evolves.

## 3. Ownership, dependency direction and extension boundaries

The architecture is layered, not an invitation to microservices or a framework for its own sake. Keep the initial implementation inside the existing application; share portable contracts and renderer primitives between projects once reuse is demonstrated.

~~~text
Domain source / existing provider / repository
    -> domain read/application service
    -> presentation adapter (pure projection wherever possible)
    -> versioned semantic model + view declaration
    -> validation / compatibility / namespacing
    -> deterministic presentation compiler
    -> approved component registry + layout / design tokens
    -> application shell / browser

User intent -> shell action dispatcher -> existing application command service
            -> domain operation -> refreshed authoritative result
~~~

| Boundary | Owns | MUST NOT |
| --- | --- | --- |
| Domain/execution plugin | Research/experiment logic, domain metrics, raw results, evidence, domain methodology | Render HTML, manipulate shell or unrelated application state, redefine common workflow |
| Presentation adapter | Translate domain facts into semantic models, labels, units, relevance, evidence references, supported view intentions | Reexecute experiments, write data, derive unsupported scientific claims, query other providers |
| Application service/API | Resource identity, existing business operations, loading, pagination, canonical reads, existing policy/validation, provider invocation | Depend on renderer or hard-code provider-specific UI branches |
| Contracts and compiler | Validate/resolve typed declarations, map semantic intent to known components, normalize states, deterministic layout rules | Query stores, run plugin code in browser, call LLM, accept arbitrary markup/JS/CSS or expressions |
| Component registry/design system | Rendering, presentation formatting, accessibility, design tokens, responsive primitives, interaction events | Direct store access, domain imports, application routing side effects, per-plugin bespoke conditionals |
| Shell | Navigation, route/state ownership, resource selection, global search/filter, panels, consistent actions/dialogs, focus, errors | Assume plugin-specific data schemas or allow providers to replace global UI |
| Artifact/diagnostics inspector | Bounded evidence drill-down, original values, code/logs, export and provenance using existing access paths | Treat untrusted artifact strings as executable markup, invent or follow arbitrary filesystem/URL references |

Adapters map explicitly rather than accessing internal data through unrestricted reflection. Backend adapters operate in the provider/runtime boundary already used by the project. Standard library SDK remains lightweight; do not introduce a mandatory frontend, validation or graph dependency to install/use it. Optional capabilities are optional. Application composition root wires dependencies; no core imports of private domain packages. Generic components do not know source provider names.

Suggested module responsibilities (adapt folder names to actual repo, do not create empty scaffolding):

~~~text
ui/
  shell/                 # navigation, routes, view lifecycle, focus
  api/                   # typed clients, cancellation, transport
  contracts/             # public schemas + generated types, semantic validators
  presentation/          # compiler, compatibility, view slots
  registry/              # built-in component definitions, discovery/registration
  design-system/         # tokens, accessibility and primitives
  semantic-components/   # findings, comparison, timelines, evidence, etc.
  diagnostics/           # raw evidence, artifact inspector, admin views
  tests/                 # contract, component, integration, Playwright
providers/<provider>/    # lives in provider project, not framework core
  presentation/          # only domain mappings / declaration + fixtures
~~~

Use typed modules (TypeScript or an equivalently strict architecture); adopt a new frontend stack only after explaining the cost and maintaining deployment/route parity. A design system (e.g. an established set of accessible primitives) is useful for consistency but does not solve information architecture. Prefer the simplest stack that satisfies all requirements. Do not require adopting a UI library in remote provider projects.

## 4. Declarative UI engine: contract-first, deterministic and extensible

The UI engine is a compiler from bounded semantic intent into a known frontend component tree. It is not an arbitrary JSON-to-HTML renderer and not a runtime agent with freedom to reshape every screen. Specify **what must be communicated**, not where individual pixels go. Use a JSON wire format (YAML may be an authoring convenience compiled to JSON). Schema files and generated types are the source of truth, synchronized with the renderer and this spec.

### 4.1 Three extension levels

1. **Declare:** use existing semantic models and built-in intents. A domain presenter maps its observations to those schemas. No frontend code or core change. Default.
2. **Compose:** declare a domain view using approved semantic sections, registered component options, stable slots and typed model references. Shell owns the route, layout, navigation and accessibility. No custom DOM/CSS/JS or arbitrary query strings/expressions. Prefer a reusable composition over an isolated special case.
3. **Extend:** if the catalog demonstrably cannot communicate needed information, create an explicitly registered, reusable semantic model/renderer as a separately reviewed framework capability. Schema, documentation, fixtures, fallback, accessibility, responsive behavior and tests are mandatory. No runtime loading of arbitrary provider-supplied executable frontend code. A new renderer is a trusted build-time extension reviewed under the component process, not an unrestricted plugin escape hatch.

A new domain needs no new core UI code merely because its values, units, entity labels or trade-offs differ. A provider-specific visualization (activation heatmap, trading equity/drawdown, ROC curve, communication graph) may be justified; first try existing comparison, time-series, matrix, curve or graph semantics. Register a generalizable capability only if needed. No domain code in the generic renderer.

### 4.2 Approved semantic vocabulary and default selection rules (initial catalog)

| User intent identifier | Model / component | Default treatment |
| --- | --- | --- |
| understand_objective | objective | Concise research question, context, success criteria |
| understand_finding | finding | Conclusion and status, uncertainty/limitations, linked support |
| compare_outcomes | metric_comparison | Baseline, value, units, direction, delta and qualification; table for multiple metrics |
| compare_trials | comparison_table | Aligned trial/dataset/metric columns, sortable, directional comparison only if comparable |
| observe_trend | series | Time/ordered-axis line, with gap handling, unit and labeled axes; explicit comparability |
| explore_relationships | graph | Labeled nodes/edges; list/table alternative and drill-down |
| explore_matrix | matrix | Labeled rows/columns, numeric scale, accessible tabular equivalent |
| track_workflow | timeline | Ordered observed/planned events, stage/attempt/lineage and outcome |
| monitor_progress | progress | Known completed/total if meaningful; indeterminate if denominator unknown |
| monitor_health | status | Status reason, freshness, intervention if warranted; no color-only meaning |
| evaluate_hypothesis | hypothesis | Claim, tests, support/contradiction, confidence limits |
| understand_decision | decision | Proposed or recorded decision, rationale, alternatives, prerequisites, next steps |
| inspect_evidence | evidence_list | Source, summary, timestamp/revision, open via scoped references |
| inspect_artifacts | artifact_list | Typed preview and download only through existing safe handle resolver |
| browse_resources | resource_list | Search/filter/pagination, labels, selection and deep links |
| resolve_intervention | intervention | What happened, consequence, supported next actions |
| configure | form | Typed fields, defaults, units, validations, descriptions; advanced settings collapsed |
| inspect_diagnostics | diagnostics | On-demand structured original data, logs, code, configuration; not first view |

Each component MUST define schema, invariant checks, allowed options (closed enums), supported states, semantic accessibility contract, events, responsive behavior, examples, negative cases and tests. Components are chosen deterministically based on intent + valid data shape + application policy. A renderer may choose a simpler accessible table, never silently switch metric meaning. Bars must use an appropriate baseline/scale; do not assume all quantities are percentages or have a maximum. Trends need an independently valid ordered axis and comparable series, not an arbitrary sequence of unlike trials. For unknown or incompatible comparison show the values separately with reason. Reference/baseline steps are not automatically observations in a trend.

### 4.3 Proposed public v1 presentation envelope

Use a new independent version, e.g. researcher.presentation/1, preserving the existing execution wire API researcher/1. The implementation must publish exact JSON Schema (including per-model discriminated unions), generated types and semantic validation, with strict required fields, explicitly optional fields and invalid fixtures. No arbitrary top-level fields except a documented namespaced extension metadata object not directly renderable. Version changes follow a compatibility policy; use a separate negotiated major for incompatible semantics.

Illustrative complete overview declaration (synthetic data; no actual trial result):

~~~json
{
  "api": "researcher.presentation/1",
  "resource": {
    "kind": "trial",
    "id": "trial-12",
    "revision": "r3"
  },
  "view": "overview",
  "title": "Held-out prediction comparison",
  "state": "ready",
  "models": [
    {
      "id": "finding-1",
      "type": "finding",
      "text": "The fitted model had lower error on this held-out set.",
      "status": "observed",
      "limitations": ["One split; not proof of generalization."],
      "evidence_refs": ["predictions-12"]
    },
    {
      "id": "mae-1",
      "type": "metric_comparison",
      "metric_id": "mean_absolute_error",
      "label": "Mean absolute error",
      "unit": "target units",
      "format": {"kind": "decimal", "precision": 3},
      "objective": {"kind": "minimize"},
      "value": 0.117,
      "baseline": {"label": "Constant prediction", "value": 0.949},
      "comparison": {
        "status": "comparable",
        "protocol_id": "heldout-v1",
        "scope": "same 120 held-out samples",
        "sample_size": 120
      },
      "evidence_refs": ["predictions-12"]
    },
    {
      "id": "evidence-1",
      "type": "artifact_list",
      "items": [
        {
          "ref": "predictions-12",
          "label": "Held-out predictions",
          "kind": "table",
          "handle": "predictions-12"
        }
      ]
    }
  ],
  "sections": [
    {
      "id": "outcome",
      "intent": "understand_finding",
      "model_ref": "finding-1",
      "priority": "primary",
      "disclosure": "default"
    },
    {
      "id": "performance",
      "intent": "compare_outcomes",
      "model_ref": "mae-1",
      "priority": "context",
      "disclosure": "default"
    },
    {
      "id": "support",
      "intent": "inspect_artifacts",
      "model_ref": "evidence-1",
      "priority": "advanced",
      "disclosure": "on_demand"
    }
  ],
  "actions": []
}
~~~

A model is typed semantic data, not a raw storage payload. Sections reference known model IDs, not JSONPath, Javascript, executable templates or arbitrary SQL. The compiler resolves intent and compatible model; optional view options must be defined by schema. The shell validates requested resource identity and generates globally scoped IDs from provider + resource + view + model/section ID. Preserve legacy route IDs, mapping additively. A plugin may recommend priorities within approved view slots, not override global navigation or mask failures. Shell determines ordering, layout, typography and maximum visible density. Stable instance ids must not be positional array indices; semantic metric/series ids remain stable across trials and data refresh.

### 4.4 Semantic model invariants

- Metric definition: stable namespaced id, human label, finite number or null with reason, unit, display format and direction (maximize/minimize/target/unknown). Target includes value/range and semantics. Ratios are explicitly fractions vs percents vs numerator/denominator; never multiply or divide by 100 twice. A missing value is not zero. Distinguish not collected, not applicable, pending, unavailable and invalid. Precision is display-only, not rounding for ranking.
- Comparison: baseline label/value (or explicit absence), dataset/split or evaluation protocol identity, aggregation and cohort/window/scope, sample size where known, comparability status and mismatch reason. Explicit target/tolerance if applicable. Include uncertainty intervals, statistical test and assumptions if actually available; don't invent confidence intervals or declare statistical significance based on delta. Compute absolute and relative change deterministically when valid, distinguish percent change from percentage points, handle zero baseline, negative values and ties. Do not conflate sign with improvement. Do not rank unlike data. Use backend canonical comparison policy if one exists; don't duplicate inconsistent ranking logic in JS.
- Series: stable metric/series identity, ordered x values with type and label (time, iteration, category), units, values or gaps, grouping, scope, and provenance; distinguish reference observations. Graphs/matrices need typed axes or node and edge ids, relation types, bounds and text/table alternatives.
- Findings and hypotheses: statement, status (proposed/observed/supported/contradicted/inconclusive/verified where warranted), evidence refs, limitations, authorship or derivation when available. A generated interpretation must not be confused with measured fact.
- Decision: recorded vs proposed, rationale, evidence, next step, authority/approval state from the application and status; never imply planned work has happened.
- Progress: known numerator and denominator or explicit indeterminate status, reason, freshness, status and failure/recovery; do not equate completed steps with scientific success.
- Evidence: opaque scoped ids/handles, label, media/type, provenance (source/version/time when known), availability and distinction between observed and inferred. Link to canonical evidence; do not manufacture provenance or expose raw paths. Large datasets use bounded paginated queries or artifact handles, not massive JSON arrays.
- States: transport/loading/empty and semantic ready/partial/stale/unavailable/error are independent of experiment lifecycle (queued/running/completed/failed/etc.). Define and validate both layers; keep last known result labeled stale when appropriate, prevent old responses from replacing newly selected resource.

### 4.5 Action and state contract

Actions are declarative descriptions of existing application capabilities, not functions or URLs a provider can invent and execute. A proposed action contains stable id, registered action kind, accessible label, applicable resource ref, typed input schema/reference, availability and disabled reason, declared confirmation/reversibility if applicable. The shell dispatches through a known handler and revalidates payload and resource at the application boundary. Visibility is not authorization. Preserve existing app checks (including confirmation for deletion), handle pending, success, failure, cancellation and refresh; never apply optimistically to unrelated resources. Use separate read/presentation and write/application service interfaces. Local UI state (selection, filters, collapsed sections, temporary inputs) belongs to the shell or component; authoritative experiment/job state belongs to the backend. Abort or ignore late results by resource and revision.

No arbitrary script, HTML, CSS, JSX, executable bindings, client fetch URLs, filesystem paths, plugin-defined global routes, network calls from renderers, implicit tool invocation, hidden command execution or direct database writes. Treat display content as inert data and validate data types and size at the boundary. Existing provider executable manifests are explicitly trusted and inherit environment; this design is not a sandbox and does not introduce an authentication or deployment-hardening project. Maintain existing deployment/listener/operation behavior, don't weaken existing checks, and avoid exposing secrets or committing real logs. Custom renderer registration follows the trusted build process.

### 4.6 Capability discovery, validation, and runtime fallback

- Publish a stable catalog (machine-readable JSON): supported versions, intents, component/schema ids, required capabilities/data fields, options/actions, fixtures and documented compatibility. Provide offline discovery and preflight commands/interfaces (e.g., list components, describe schema, validate spec/fixture); exact command names must be implemented and documented. Validation errors identify provider/resource/view/section, JSON pointer, expected vs actual, remediation; avoid leaking secrets.
- Providers advertise capability via explicit manifest method or declared presentation version. Absence is valid. Do not infer capability from provider name or inspect implementation code. Query only supported methods. A host API chooses the highest mutually supported explicitly declared version, not a speculative future version. Preserve wire contracts and request/response envelope semantics. Stable dictionary keys, bounded payloads, reference integrity, unique ids, known enums, finite values, compatible model/intent, supported resource and no illegal slots/actions are merge/runtime checks. Keep schemas and generated types synchronized.
- Allow additive optional fields by documented compatible extension rules; do not silently accept unknown executable fields or unknown model/intent identifiers. On a malformed optional section, suppress that section, show a clear localized unavailable state and record diagnostic; keep valid siblings. If envelope/root version or identity is invalid, reject the new presentation and fall back to existing normalized projection. Never render an unknown component as arbitrary dynamic HTML. Capability timeout or failure must not break another provider or prevent legacy detail/evidence access.
- Resolve namespaced evidence and actions through the host's existing provider/resource routing. Handle missing/expired source, unsupported format, no data, delayed network, missing capabilities, invalid spec and version mismatch with explicit states. Legacy diagnostics remain available and read-only by default; fallback must not silently hide critical facts. Cache by provider/resource/view/revision, cancel stale loads and bound list/preview sizes; no unbounded scans or render-time compute.
- No rendering-time LLM calls. AI authors presentation specs and maps before deployment; generated summaries at runtime, where already a domain capability, are explicitly attributed to evidence and do not control component layout or actions.

## 5. Application UX: common shell with domain interpretation

Map familiar views into common workflows: find campaign/run; understand research objective and current status; compare trials/hypotheses; inspect findings and supporting evidence; see the director/next step and required intervention; trace lineage/workflow; investigate artifacts, logs and configuration. Organize a campaign overview around questions: what is being tested, what has been learned, what remains uncertain, what happens next and what requires intervention? A trial makes observed outcomes and baseline prominent; diagnostics are available on demand. The main navigation and selection behavior do not change per provider.

| Example domain | Essential | Context / drill-down | Exceptional visualization (only if justified) |
| --- | --- | --- | --- |
| Model/knowledge transfer | Transfer outcome vs baseline, commitment, task metric, frozen vs trained protocol | Layer effects, packet provenance, ablations/seed variance, artifacts | Activation/memory matrix |
| Market/quantitative research | Hypothesis, out-of-sample return/risk, benchmark and direction | Cost, spread, positions, fills, evaluation period | Equity/drawdown chart |
| Reliability and monitoring | Detector quality, false positives/negatives, operating threshold, known uncertainty | Model/dataset/split, reason, evidence | ROC/precision-recall curve |
| Agent simulation | Task success, agent decisions, intervention and environment state | Timeline, communication payload refs, run config | Agent communication graph |
| Device management | Current restrictions, allowance/status, required intervention | Time usage by app/day, device evidence, logs | Usage time series/schedule |

This table is a cross-project design example, not evidence that these integrations are installed. Choose actual supported metrics from the plugin and inventory. Do not make domain-specific changes to a shared shell just to implement a new view.

## 6. Researcher integration and compatibility/migration

### 6.1 Existing baseline interfaces (verified in the published repository)

- [Provider contract](providers.md): researcher/1 executable with explicit methods; graph Python adapter/remote bridge; Explorer optional methods explorer.runs(live), explorer.detail(key), explorer.artifact(key,handle), explorer.devices(). They use named params, JSON results and existing manifest trust boundaries.
- [SDK](../researcher/sdk.py) and [bridge](../researcher/bridge.py): shallow state patches, per-step _view, subprocess protocol and capabilities. The SDK removes _view before invoking the next step; keep this behavior and journal/resume semantics.
- [Explorer progress projection](../web/progress.py): local execution/queue, history, SDK journal _view, external providers from RESEARCHER_PRIMARY_EXPLORER and RESEARCHER_EXPLORERS, namespaced secondary IDs and existing artifact resolution. Current provider detail may have history/execution projections. Preserve source identity, primary unprefixed IDs, secondary namespaces, old links and artifact handles.
- [API](../web/app.py), [navigator routes](../navigator/routes.py), [record service](../web/service.py) and [browser workspace](../web/static/workspace.js) / [record inspector](../web/static/records.js): multiple existing sources, campaign tree and all runs navigation, workflows, timelines, state/changes/artifacts, saved records, search/filter, device/server status, brainstorming/handoff/proposal seed, diagnostics and administrative actions. Existing browser smoke is [navigator/browser_test.mjs](../navigator/browser_test.mjs), not a full Playwright suite.
- Existing per-step presentation hints: phase, title, guide, unit, columns by metric key (label, description, stable series), trend exclusions, optional ratio formatting, positive total for fractions and other supported metadata. Preserve documented and observed legacy semantics. Files may contain inline values or opaque handles; existing predictions format and generic inspection must continue.

Re-audit the actual refactor checkout and configured external providers before implementation. The published repo does not establish the inventory or compatibility of every external provider. Keep existing CLI, SDK, graph, storage, job protocol, data and REST contracts; additions are optional. Preserve current deployments, legacy app entry points, local/remote providers, historic records, old links, routes, read/write workflows and feature parity. No database reshape, reset or costly training to enable the new UI. Coordinate with the existing backend refactor; do not bypass typed domain contracts introduced there.

### 6.2 MUST NOT require existing plugins to be rewritten

Separate three categories:

| Existing plugin | Required work for compatibility | Optional work to gain better native UI |
| --- | --- | --- |
| Execution/research/queue/profile-only or legacy Python adapter | None; do not alter execution API, state or stored results | Add separate presenter if domain-specific information is not already exposed |
| Explorer provider returning v1 run/detail/artifact/device payloads | None; host translates with legacy compatibility adapter | Add optional semantic presenter capability and fixtures |
| SDK journal provider returning _view, or historical run with no hints | None; host normalizer preserves _view and evidence | Add semantic presentation for future results only; leave history readable |
| Provider with custom visualization in an external project | Keep legacy view/preview working if present; inventory first | Replace bespoke UI with declarations where possible; register genuinely new renderer if needed |
| New AI-authored UI/UI-related extension | Must comply with published semantic contract and catalog | No bespoke frontend code unless a new reusable capability is approved |

Old plugins should render at least their current information and features even if richer semantics are unavailable. Do not mislabel unknown metric direction/comparability or invent findings to fill empty primary slots; provide accurate legacy overview and a clearly labeled original-evidence view. For ambiguous legacy values retain documented legacy rendering or mark not comparable, never silently normalize scientifically. No provider has to supply impossible baseline/provenance for historical data. If a specific installed provider fails the compatibility suite, fix host compatibility first; request approval before changing any external repo. Do not confuse presentation adapter migration with domain plugin rewrite.

### 6.3 Proposed additive provider capability and migration how-to

Preferred capability: optional explorer.presentation(key, view) returning the independent researcher.presentation/1 envelope. It is a read-only method, JSON via the existing researcher/1 request/result envelope, not a replacement for explorer.detail. Provider manifest adds it only when implemented. The provider receives its original local key; the host owns namespacing. Define allowed view identifiers and version negotiation in schema/docs. Existing consumers ignore the optional method. The exact endpoint/negotiation design must be implemented and published; preserve explorer.runs/detail/artifact/devices and existing responses/paths. Do not require clients or providers to upgrade simultaneously.

For legacy-only provider, host invokes its existing detail/projection and runs one pure adapter, not a per-domain frontend fork. For SDK journal, map per-step _view.title/summary/metrics/presentation/total/files. For legacy history, execution, and record service, normalize canonical facts, lineage, observed status and artifact relationships. Existing presentation columns/phase/guide etc. map to semantic labels/series/description/workflow where valid. Preserve trend exclusions and ratio semantics. Do not double-interpret total or format; labels and exact values remain visible. Map existing actions via the application action registry. Diagnostics keep source values and links without requiring raw records to be the default UX.

To modernize an external provider (optional separate PR in that project):

1. Inventory current manifest, methods, valid v1 request/reply shapes, metrics, evidence ids/handles and supported workflows. Freeze sanitized golden fixtures and old output contract. Never copy credentials, client data or production artifacts.
2. Write an information architecture sheet for common tasks. State which information is essential/contextual/advanced/diagnostic; define scientific meanings, definitions/directions, units, baselines, protocol and limits. Choose existing intents/components from the catalog.
3. Add a separate pure domain presentation mapper and versioned fixtures. Input existing results/read model, output semantic models, declarative sections and scoped evidence/actions. Do not modify execution logic, journal state, database records or imports from unsupported core internals. Preserve output and artifact handles.
4. Add optional explorer.presentation to the provider manifest/method dispatcher; implement read-only lookup using original resource key and existing evidence catalog. Return the existing outer wire envelope. Advertise a compatible presentation version through the published discovery contract. Keep all prior methods unchanged. If there is no Explorer provider, add a presenter only if it serves a real task; never require one for execution.
5. Run manifest and schema preflight, positive/minimal/malformed fixtures, unit tests on transforms (especially metrics and baselines), v1 regression round-trip, mixed-provider rendering, task and Playwright tests. Old host must still work with new plugin; new host must work with unmodified old plugin.
6. Roll out opt-in on safe fixtures, then actual read-only provider smoke if available. Compare original and new data for correctness. Document support matrix, compatibility, known gaps, migration version and rollback. Disable optional capability or new renderer to roll back without changing saved results. Explicitly mark unavailable real integrations NOT VERIFIED.

Do not add special case if provider == X in framework files. Do not fork shell, invent component names, embed charts as uncontrolled HTML, load provider JS at runtime, decompile the application's private data model, or change core contracts just to avoid writing a mapper. If an extension is impossible with current supported primitives, file a capability proposal using Section 7 and stop the unsupported portion until the capability is accepted.

## 7. AI authoring kit and extension governance

AI agents do not get permission to invent the system. Every extension MUST start from public docs, schema registry and runnable template, not grep-and-copy internal implementations. The extension should live outside the core application when possible. Make documentation machine-oriented and human-readable; exact signatures, required versus optional, defaults, valid examples, invalid examples and actionable errors. Link normative sources, avoid duplicating rules in prompts that can drift.

### 7.1 Required authoring artifacts

Implement and keep synchronized:
- Public canonical JSON schemas, generated frontend types and language-neutral contract examples (minimal, complete, incompatible version, missing/null, invalid fields, reference mismatch). Define maximum sizes and allowed options; discriminator per component type.
- Component registry/capability catalog with intent/model schema versions, allowed action events/slots, standard state behavior, example screenshots/fixtures, usage and non-use cases.
- Starter provider template for declarative presenter (externally installable; no graph dependencies unless necessary), example existing v1 adapter, mixed-provider fixture and custom component template. Exact quickstart and runnable commands, validation/preflight, debug errors, lifecycle and compatibility.
- One external author contract harness, offline and deterministic. It can validate a manifest, sample requests/replies, declarations, bindings, evidence refs, metric invariants, unknown versions, and fixture render. It reports specific fixes, not just failed. No access to production environments required.
- Reference designs and wireframes; design token catalog; UI behavior/route matrix; test selectors based on roles/labels and stable ids. Document how to add an intent vs model vs component vs view vs adapter, and when *not* to add anything.
- Test fixture directories per provider/view; synthetic normal, sparse, malformed, error, delayed, large, historical, mixed-provider. Maintain portable testing interfaces so new providers can run contract tests without installing core frontend dependencies.
- Machine-enforced architecture import/dependency graph, registry/schema synchronization, no forbidden dynamic renderer or custom styling paths, no hidden side effects, no unknown action/intent/model, no ad-hoc provider-name conditionals in shell. Typed build/lint, runtime validation and contract tests. Every exception is narrowly documented and independently reviewed; no suppressions just to pass CI.

### 7.2 Capability-proposal template for a genuinely new component

Record: task not solvable by existing intents; actual example data shape; why composition/table/graph/etc. is insufficient; reusable semantic concept not provider name; proposed intent/model/schema and slots; alternative/fallback; state/error/empty behavior; bounded input and performance; formatting and units; a11y and keyboard/text equivalent; responsive and interaction contract; registry/version compatibility; synthetic fixtures/negative cases; screenshot/task tests; expected reuse; rollout/rollback. Require independent design and architecture review, implementation inside the registered renderer boundary, and automated verification. Only the approved capability is added. No silent fallback that misrepresents data. Revalidate existing providers and examples before merging. New app-only shell features require a separate product decision.

### 7.3 Integrate with AGENTS.md and CLAUDE.md

Keep root instructions short and reference this normative file. Merge rather than overwrite existing instructions. For another project copy this document to its docs and link the application-specific brief, schema/catalog and authoring kit. External provider repositories link to the exact compatible public version/commit and local fixtures, not undocumented core internals. Suggested instructions (adapt paths once implemented):

~~~text
For any UI, plugin, or presentation work, read docs/ux-engineering.md,
the application UX brief, published schemas/component catalog and provider
contract first. Follow the compatibility-first plan and existing AGENTS
instructions. Select the smallest supported extension point from the
catalog. Do not write custom UI code for ordinary plugin data. Use only
approved semantic models, intent identifiers, slots and action handlers.
No core edit, domain-specific shell branch, arbitrary HTML/JS/CSS, raw
record dashboard, unregistered widget, implicit capability or wire change.
If no supported composition fits, submit a component capability proposal;
do not invent one. Preserve old plugins, IDs, routes, artifacts and flows.
Use the templates and write realistic positive/negative fixtures, contract
tests, browser task and accessibility tests. Run the documented commands
and two independent UX review passes. Fix and rerun; record screenshots,
actual results, assumptions, skipped checks, compatibility and rollback.
Do not claim design approval, test results or live compatibility without
evidence. Stop on an unmet gate. Do not weaken tests to reach green.
~~~

### 7.4 Specialized agent prompts (roles may be separate fresh contexts)

Use independent agents or isolated reviewer contexts; give critics actual artifacts and task/evidence, not the implementer's self-assessment. Do not pretend independence if only the same agent/context is available; record limitation and run the strongest available scripted checks.

| Role | Assignment / output |
| --- | --- |
| Product designer | "Do not code. Identify users, jobs, primary questions, frequent and high-cost tasks; define outcomes, success criteria, and scope. Challenge features that do not serve a task." Output brief and task list. |
| UX architect | "Map navigation and user journeys against the brief. Classify information by priority/disclosure, eliminate clutter, propose three alternatives with trade-offs, choose one and produce responsive wireframes for all states." Output IA sheet and decision. |
| Information designer | "Map domain facts to canonical semantic models; specify metric meaning, units, direction, comparison, confidence and provenance. Expose evidence and caveats. Reject invalid ranking and unnecessary charts." Output data-to-view map and fixtures. |
| Visual designer | "Apply central design tokens and known patterns; render realistic wireframes including narrow/large/error states; improve hierarchy, spacing, accessibility and density. No arbitrary plugin styling or copying proprietary interfaces." Output annotated design. |
| Extension author | "Develop only from public SDK/schemas/catalog/template. Prefer declarative spec and pure mapper. No core changes; validate output and return runnable examples, fixtures and contract tests. Report unsupported capability rather than inventing." Output external extension. |
| Frontend engineer | "Implement approved engine/shell/component at correct layer; preserve old APIs and workflows; enforce schemas, deterministic rendering, failure/recovery and responsive states. Add integration/browser tests; do not change scientific results." Output diff and command evidence. |
| Independent visual/UX critic A | "Inspect actual screenshots/DOM on the running application, not just code. Evaluate five-second understanding, hierarchy, pressure on primary action, clutter, legible chart labels, cross-plugin consistency, all states and accessibility. Remove or consolidate needless UI. Give severity, screenshot, location, repro, user impact, and proposed minimal fix." |
| Independent task critic B | "Start with a fresh browser and the task brief only, not implementation knowledge or selector instructions. Try realistic tasks across providers, unknown/legacy and failure cases. Record completion, accuracy, interactions, time, obstacles and evidence. Test keyboard and mobile. Do not accept screenshots as proof of functionality." |

Feedback must be reproducible, actionable and prioritized. Reviewers can veto release on failed gate and recommend removal or consolidation rather than adding more controls. Iterate implementation, test and repeat reviews after meaningful changes.

### 7.5 Clean-room AI extensibility acceptance test

Provide an independent AI author only the published SDK/contracts, schema files, registry, template, fixture and public API. Have it create a new domain presenter, validate and render its new views next to an old provider, add a meaningful domain metric and unsupported-intent negative case; optionally test the approved custom component process separately. It must finish without modifying core, internal imports, inventing fields or undocumented manual workarounds. Record confusion/failed assumptions, time/attempts, any core edits, documentation gaps, and test evidence. Improve docs/contracts and repeat until it succeeds. Measure percent of routine extensions achieved solely through declarations, defects escaping validation, reuse of existing components, compatibility failures, and time/effort to extend. Do not optimize for arbitrary code volume.

## 8. Automated UX verification and release gates

### 8.1 Test pyramid and fixture matrix

1. Pure mapper and compiler unit tests: exact metric semantics, malformed input paths, ids, reference integrity, model/intent compatibility, state/error, action eligibility, deterministic output, unknown versions, extension registration conflicts and absence.
2. Contract/regression tests: old v1 provider and SDK without new hints, old payload with all hints, journals/history/queue/records, new provider, multiple providers with same ids, mixed old/new version, missing/failed provider, missing artifact, no unauthorized core change. Assert namespacing, stable links, history byte preservation and existing action behavior. Test loss/winner vs score, percent vs ratio/count, negative/zero/null/non-finite, ties, zero baseline, non-comparable data and partial uncertainty.
3. Component tests: loading, empty, partial/error, long labels, unknown/oversized data, focus, keyboard, responsive layout, table/chart equivalence, no user-supplied markup execution, stable events and IDs, accessible name, boundaries.
4. Integration: actual app served locally, deterministic fixtures/routes or disposable store, provider calls through real wire where possible, no production write, expensive GPU run or destructive cleanup. Run existing suite, original CI and smoke tests; no weakened coverage/assertions.
5. Playwright end-to-end and visual tests with fixtures, task-based independent reviews. Include real configured plugin read-only smoke where available and authorized; otherwise report NOT VERIFIED for that integration instead of extrapolating.

Required matrix: old no-hints, old presentation hints, native v1, unknown schema/component, corrupted section, stale/partial, empty/no results, one trial, many trials/paginated long data, mixed providers / duplicate local ids, missing baseline/ref/metric direction, correct losses and ratios, successful/failed/queued/running/stopped job, delayed/reordered responses, provider unavailable/timeout, missing artifact and action failure. Include synthetic datasets clearly identified as such. Capture both desktop and mobile and a keyboard-only path. Each new renderer adds its own edge cases.

### 8.2 Playwright procedure (implementation target)

Add a dedicated UI test configuration using the existing app build/serve path and deterministic seed fixtures. Pin test dependencies, browsers/runtime/fonts; do not add mandatory Node dependencies to the core SDK. Document exact setup, run commands and supported platforms after implementing. Configure webServer to start app on isolated local port and temp stores; ensure shutdown. Use Chromium desktop and mobile/touch emulation, additional engine(s) when feasible, 1440x900, 1024x768, 768x1024, 390x844 and 320 CSS px narrow layout. Test zoom/reflow and keyboard focus separately. Use accessible role/name locators for user actions; use test ids for non-semantic visual targets only. Avoid arbitrary sleeps; wait for observable ready state and explicitly test delays/out-of-order requests. Fail on unexpected page errors, HTTP failures, controls without behavior, page overflow or missing data. Don't dismiss real failures by adding retries or golden updates.

Illustrative test shape (not existing executable code; adapt accessible names and fixtures to the approved design):

~~~ts
import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

test("read result, inspect evidence, return to selected trial", async ({ page }) => {
  // Use fixture application configured by the test runner; never a live store.
  await page.goto("/");
  await page.getByRole("link", { name: "Synthetic held-out trial" }).click();
  await expect(page.getByRole("heading", { name: "Held-out prediction comparison" })).toBeVisible();
  await expect(page.getByText("0.117", { exact: true })).toBeVisible();
  await expect(page.getByText("0.949", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Evidence" }).click();
  await page.getByRole("button", { name: "Held-out predictions" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Held-out predictions" })).toBeFocused();
  expect(await page.evaluate(() =>
    document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy();
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await expect(page).toHaveScreenshot("trial-overview.png");
});
~~~

Screenshot review process:
- Capture actual screenshots of each changed view/state at desktop and mobile fixture sizes plus key cross-plugin comparisons. Disable animation or wait for ready, use deterministic time/data/fonts, mask only truly volatile non-informational pixels. Review full page and key regions. Save screenshots/traces/videos/axe reports on failure and representative approvals; never commit private evidence or secrets.
- Visual baselines detect unintended change, not enforce old clutter. Inspect image diffs; approve and regenerate only intentional design changes with rationale after behavior, semantic and accessibility checks pass. Check clipping, overlap, overflow, focus, alignment, chart axes/units/legends, readable text, whitespace, row/column association and mobile action affordances; document actual findings and fix.
- Journey tests: find current campaign, identify objective, current stage and latest outcome; compare to baseline and explain metric direction/limits; trace finding to supporting trial/artifact; inspect scientific decision and whether action required; select another plugin, return to original state and open deep link; search/filter, campaign tree/all runs, workflow stage and saved record; preview state/changes/artifacts, device/status, existing brainstorm/handoff and admin operations with disposable fixtures. Validate existing intentional actions and failure/confirmation, no cross-provider bleed or late-response overwrite.
- Review no data, empty result, partial data, large data, network error, interrupted/slow requests, stale view and unsupported capability. Missing data must remain missing, not become a zero or blank success. Confirm action labels and feedback.
- Keep existing browser smoke and API tests until an equivalent or stronger suite is demonstrated, not merely syntax checked. CI must execute the real browser suite. Use test traces and screenshots with version, fixture and viewport identification.

### 8.3 Accessibility requirements

Target WCAG 2.2 AA and independently test; do not claim conformance solely from axe. Use semantic native controls, labels, accessible names, landmarks and headings, meaningful focus order, visible focus, keyboard access, escape/close dialogs, focus restoration, text alternatives for data visualizations, accessible tables and data export, no color-only meaning. Minimum contrast: 4.5:1 normal text, 3:1 large text and relevant non-text UI indicators; verify applicable exceptions rather than blindly asserting compliance. Target controls at least 24x24 CSS px under applicable WCAG rule, prefer 44x44 for touch where feasible. Support zoom/reflow (320 CSS px width except inherently two-dimensional content with accessible local scrolling), reduced motion, explicit status messaging/appropriate live announcements, avoid hover-only controls and inaccessible drag-only interactions. Check keyboard manually/scripted, a screen-reader smoke where available, and actual mobile devices/human participants when practical. Report automation limitations.

### 8.4 UX evaluation rubric and acceptance criteria

Score each dimension 0 (fails/blocker), 1 (bad), 2 (usable with significant friction), 3 (acceptable), 4 (excellent). Weight as below and compute sum(weight * score/4) out of 100. Each reviewer provides concrete observed evidence and severity, not just a number. Default gate 85/100 and no dimension below 3; unknown/unexecuted mandatory check is not a pass. Tune the goals explicitly from real task baseline, never loosen to pass. Accessibility, data truthfulness, functionality, compatibility and irreversible-action correctness are hard blockers regardless of score.

| Dimension | Weight | Observable evidence |
| --- | ---: | --- |
| Information hierarchy and orientation | 15 | Can explain purpose/current outcome within ~5 seconds from first view |
| Semantic accuracy, trust and evidence | 20 | Correct units, baseline/direction, missing states, provenance and user decision |
| Workflow/task success | 20 | Required tasks completed correctly, frequent workflows generally 1–3 interactions from relevant starting point; record steps and time |
| Visual clarity/density | 10 | No redundant/filler elements, raw data only when needed, readable labels and spacing |
| Cross-plugin consistency/extension fitness | 10 | Common mental model and controls; no core changes for routine plugin |
| Accessibility | 10 | Keyboard/focus/labels/contrast/reflow/alternatives plus axe checks |
| Responsive behavior | 5 | No unintended page overflow/clipping; touch controls and relevant data usable |
| State/recovery/accessibility of evidence | 10 | Empty/loading/error/stale/partial, retry, trace and artifacts, no misleading success |

Two mandatory independent UX passes (in addition to code bug sweeps): A visual/heuristic critic inspected screenshots and real interface; B fresh task simulation and interaction critic. Run after each meaningful UI stage and again on final build. Fix blockers/high findings, add regression tests and repeat as necessary. AI critics approximate humans; no claim of participant usability/accessibility certification without actual participant evidence.

## 9. Refactoring execution plan and gates

Follow any current owner-approved compatibility-first plan; this is an isolated UI phase after stable backend boundaries. Work on dedicated branch/worktree; record current HEAD and actual existing docs, deployed providers, test status and coverage. Keep current UI accessible during migration. Do not merge/push/replace deployed UI unless authorized. Do not refactor domain execution or storage, alter auth/network/bind/listeners or launch experiments for this effort. Preserve existing safety and confirmation semantics. Make each phase reversible and checkpoint with a report.

| Stage | Deliverable and gate |
| --- | --- |
| 0. Inventory and characterization | Actual current source, all routes/APIs/workflows/provider inventory/feature parity checklist, current screenshots and synthetic fixtures, fresh baseline tests and performance. No guessed integration claims. |
| 1. UX and information architecture | Brief, task matrix and alternatives; choose approved wireframes with realistic multi-domain data, design system tokens and disclosure. No architecture bypass. |
| 2. Contracts and compatibility | Versioned schemas/catalog, pure legacy mappings, typed domain presentation models, contract validator, error mapping, fixtures incl. old saved data. Verify old wire/API behavior and no mandatory SDK deps. |
| 3. Engine and shared UI primitives | Deterministic compiler, controlled registry and approved renderers, shell/routing/client/state, optional new provider capability, fallback and scoped references/actions. Component and contract tests. |
| 4. Views and migration | Implement priority workflows using declarative components. Maintain legacy fallback/deep links and functional parity. Use old providers unchanged, add synthetic native presenter, optional pilot external provider only with permission. |
| 5. Verification and AI authoring | Playwright matrix in CI, accessibility, two independent critic passes, documented authoring kit, clean-room extension exercise, compatibility and negative tests. |
| 6. Rollout and final audit | Opt-in UI until parity, performance and quality gates met; rollback switch to existing UI and no data changes. Update docs, known limitations, release checklist and decisions. No unapproved deprecation. |

After every stage run two bug sweeps: A static/contract/architecture review of diff and affected callers; B dynamic/adversarial/regression verification on fresh fixtures (concurrency/failure/late responses where applicable). Fix confirmed issues and repeat impacted tests, run full baseline suite/CI, preserve existing coverage threshold (and no regression without approved justification), original SDK/runtime/legacy provider behavior. For UI stages also run critic passes. Record actual commands/exit codes/counts/coverage/fixtures, skipped/blocked tests and reason, screenshot paths, remaining risks, compatibility matrix, rollout/rollback. A failed mandatory check blocks completion; distinguish mock vs real checks. No costly live training or production mutation as test. No invented test results.

### Final definition of done

- User can answer primary questions and complete existing high-value tasks without interpreting raw records; no loss of historical evidence, actions, routes or meaningful scientific qualifications.
- Stable shell and reusable component system; native declaration schema/catalog and validator; old data/providers render unchanged with documented fallback; no changes required to external domain plugin code.
- Routine AI extension authored from public docs/template only, with strict validated contracts and no framework/source hacks. New component proposal required for a real grammar change.
- All prior and new contract/unit/integration/browser tests pass, accessibility checks and two independent visual/task critiques recorded, critical/high issues fixed. Real unavailable integrations explicitly NOT VERIFIED.
- Clear docs, actual commands, examples, versioning, compatibility guarantees, limitations, opt-in rollout and rollback. No UI compiler or feature declared implemented merely because this design document exists.

### Inspecting a loop

Workflow begins with a horizontally scrollable row of stage cards for the selected loop. Use the recorded stage names and the provider's declared timeline when available. Each recorded card selects its own snapshot and opens its evidence. Present captured prompts, outputs and decisions under their own labels, with the complete stage record available for inspection. Stages without recorded evidence remain visibly distinct. Preserve the run, loop and Workflow view when opening evidence. The host owns rendering, navigation and keyboard-accessible controls across providers.