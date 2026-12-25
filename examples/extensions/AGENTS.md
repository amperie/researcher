# External Researcher extension instructions

- Read the installed public schemas, SDK, and matching extension guides before writing code. Keep this project outside the framework repository when developing a real provider.
- Use only declared v1 subprocess methods and common JSON values. No imports of framework implementation modules, direct shared-store writes, UI shell or route mutations, or writes to framework-owned state/checkpoint IDs.
- Declare only actual capabilities, stable identifiers, units, comparison objective, uncertainty, and explicit failure semantics. Make deterministic fixtures and bound timeouts; never replay a potentially completed effect without the documented reconciliation procedure.
- Start from the closest starter and its README. Run manifest/campaign/profile preflight, actual protocol smoke, run/resume in fresh disposable storage, then deliberately test malformed responses and unavailable methods.
- Do not modify the framework to make an extension work. Report an unsupported capability and request a reviewed additive contract. Keep generated results, journals, credentials and local runtime directories untracked.

- For UI presentations, follow the [normative UX specification](../../docs/ux-engineering.md)
  and [semantic presentation guide](../../docs/extensibility/semantic-presentation.md).
  Discover the installed schema and component catalog via SDK/CLI; reuse existing
  intents and models, validate all views, and test missing/incompatible data,
  artifact references, and old-host detail. Do not invent options, arbitrary
  actions, model properties, custom components, JS, HTML, CSS, or frontend code.
