# Project instructions

Follow [AGENTS.md](AGENTS.md). Start with [the public SDK reference](docs/sdk.md) and [provider contract](docs/providers.md). Use existing public extension points, not private core imports. Test in isolation and report unverified external integrations explicitly.

For UI work, follow the normative [UX engineering specification](docs/ux-engineering.md)
and [semantic presentation guide](docs/extensibility/semantic-presentation.md).
Do not invent plugin-specific frontend interfaces or skip the public contract and
registry extension process. Follow the mechanical compatibility and browser
gates in [AGENTS.md](AGENTS.md); the legacy root remains the rollback path.
