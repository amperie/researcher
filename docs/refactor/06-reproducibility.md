# Phase 6 — Reproducibility, diagnostics and performance

Gate: **500 tests passed**, combined statement/branch coverage 83.11% on a fresh Python 3.12 Linux environment installed with the tested dependency constraints (baseline 81.82%).

- Add versioned reproducibility manifests alongside, not inside, v1 scientific results; preserve original raw result payloads. Record observed input fingerprints before effects, distinct run IDs, actual trial seeds, unknown remote inputs and post-effect generation baselines. Strict resume comparison is opt-in; old journal rows remain readable.
- Add correlated structured events with opt-in stderr output and provider environment IDs without changing stdout JSON. Logging failure cannot turn a successful effect into a failed effect.
- Add Python 3.12 Linux constraints and validate the installed SDK wheel without dependencies; constraints are tested versions, not a platform-independent hash lock.
- Add bounded history index and opt-in cursor pagination while maintaining historical unlimited output. Paired 3,000-file synthetic benchmark: median 229.85 → 49.81 ms; warm 172.51 → 48.31 ms; 15,000 → 3,000 parses. Cold 247.01 → 298.06 ms, a real trade-off. Pagination is not a stable snapshot and still discovers source files.

Independent sweep 1: source inspection of fingerprint identity, strict resume, mutable inputs, event failure isolation and cache staleness; corrected input capture order, generation baselines, unsafe metadata URI/unicode handling and independent run IDs.
Independent sweep 2: actual journal/SQLite and provider subprocess replay, legacy raw result equality, deterministic graph fixtures and cache equivalence under file rewrite; targeted independent checks (60 reproducibility, 38 history) plus 500-test regression gate. Clean constrained environment passed pip check; installed dependency-free SDK smoke and schema access passed.

Limits: no remote worker dependency introspection, production dataset audit, GPU benchmark, or live external services exercised. Observations do not prove scientific reproducibility. Final phase will repeat installation and end-to-end gates.
