# Extension development

Follow [AGENTS.md](AGENTS.md). The Researcher SDK and versioned JSON wire schemas are the integration surface. Providers are separate trusted executables, not core imports. Keep contract tests and disposable run/resume examples with your extension.

For semantic presentation, use the published SDK schema/catalog and the normative UX
specification linked in AGENTS.md. A provider cannot register custom frontend code
or grant host write capability.
