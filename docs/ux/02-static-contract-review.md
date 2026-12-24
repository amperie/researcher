# Stage 2 adapter and independent contract/SDK review

## Mapping checks
- New pure `web/semantic_adapter.py` does no I/O, scopes opaque IDs by host scope, fingerprints authoritative raw detail, maps source records to typed envelope, copies inline evidence, and never authorizes a filename, URI, or provider handle from the wrong source.
- `/tmp/researcher-p6-clean/bin/python -m pytest -q tests/test_semantic_adapter.py`: **35 passed** (0.43s); 6 legacy sources × 4 views strict validated, actual queue projection, projected remote execution/pending, failed result evidence, exact scope and stage selection, record panels and stored family links, invalid numeric/hints, immutable evidence, bounded malformed data.
- `git diff --check`: passed.
- Limits: legacy data with unknown comparable protocol is not ranked, and original evidence/diagnostics remain the source of truth. Legacy unsupported artifact URIs/filename-only references cannot produce a verified blob preview. Bounded projection may omit excess data with explicit partial state. Record panel order is not an execution chronology.

## Independent contract/SDK static and dynamic sweep
- `researcher/semantic.py`, schema, catalog, CLI and ProviderManifest discovery: additive manifest/version discovery, strict opt-in authoring vs permissive old manifest reading checked; all JSON schema keywords used are covered by custom shape checker. Strict validation and runtime compile separate diagnostics from actual action authority.
- Exercised all 389 paths of the canonical positive fixture with six malformed replacement types (null, bool, number, object, list, text), **2,334 mutations** across both strict/runtime validators. No unexpected exceptions; only intended ContractError from strict or localized/fallback result from compiler.
- Confirmed validator issue sent to contract owner: fraction metric value=.5 and baseline=.4 with interval [-1,2] accepted; interval uses same units and should obey declared scale/count constraints. Also series shared axis representation checked only inside each individual series, not across series, permitting incompatible ordinal or temporal x representations across peer series; owner requested enforce or document normalization. Independently considered reference collisions, budgets, duplicate IDs, action/model compatibility, and discovery; no additional blocking issue confirmed.
- No production services, writes, remote calls or expensive computation used.
