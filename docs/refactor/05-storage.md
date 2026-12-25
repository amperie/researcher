# Phase 5 — Canonical evidence, projection intent and artifacts

Starting commit: `17f2c30`. No production data migration. No UI redesign.

## Delivered

- Default Mongo memory storage atomically writes a versioned, content-hashed projection intent with the canonical record. Per-target vector/graph effects, attempt status, exact custom plan, derived graph payload and owner are fenced. Old record IDs and document reads remain compatible. Custom document stores without the durable capability retain their documented legacy behavior.
- Repair and tombstone APIs are explicit (dry-run default for reconciliation); stale managed search hits are not silently treated as current. Independent target/batch errors do not discard later canonical records. Uncertain effects require an operator to verify quiescence. Existing graph rebuild operation is non-destructive unless whole-domain reset and quiescence are explicitly confirmed.
- New graph trial records are scoped by original run identity and provider experiment ID. A canonical Mongo document or local SQLite row exists before tracking starts; tracking publication is fenced to the original destination. A lost response does not automatically create a second run. Historical Mongo IDs/JSONL/lookup APIs remain readable; root result ambiguity never joins by weaker title alone. Pure run/experiment record builders, vector views and relation transformations separated from the large defaults module, retaining imports.
- Durable artifact spool uses per-artifact locking, atomic verified payloads, target identity, durable upload receipts, explicit status/inspection, checksum verification, and safe pending/reference resolution. Non-spooled configuration stays compatible and cannot promise replay after unavailable storage. Maintenance will not delete based on incomplete scans and protects canonical result, memory, checkpoint and pending artifact references.

See [storage contract](../storage.md) for guarantees, explicit recovery, legacy compatibility and migration constraints.

## Independent bug sweeps

A (static): canonical vs derived write order, competing updates, ownership, identity/legacy aliases, stale projection and tombstone reads, target changes, graph rebuild and cleanup scope reviewed. Fixed rejected candidate memory overwrite, loss of raw local provider fields, tracking target mismatch, ambiguous archive joins, stale JSONL source selection, no-op graph upgrade, failed batch truncation, spool publication races, incomplete scans and missing canonical-result/checkpoint cleanup references. No automatic destructive migration or unverified external retry.

B (runtime): actual SQLite multiprocess test 24 submissions/8 processes produced one canonical row and one tracking claim, 18 JSONL exports/6 processes one line; rejected conflicting trial and explicit reconciliation after interrupted tracking. Real filesystem obstruction retained 300,000 bytes in spool and repaired with verified exact SHA and canonical URI on a fresh controller. Receipt worked offline; tombstone prevented resurrection. Mongomock + independent projection sinks exercised canonical-first failure, later batch persistence, same-ID conflict, repair only after quiescence and deletion. Historical reads and plugin-shaped results also exercised.

Actual private MongoDB, vector, graph, MinIO/S3 and MLflow service deployments are **NOT VERIFIED**. The single-document/SQLite guarantees apply to cooperating writers and tested adapters; no distributed atomicity is claimed. No pusher/merger/deployer invoked.

## Local gate

- Full suite: **475 passed in 64.96 s**; combined branch/statement coverage **82.99%** vs 81.82% baseline.
- Independent final targeted suite: **97 passed in 5.83 s** (both new and legacy fixtures, including architecture gate).
- Initial full run caught direct SQLite access in maintenance; moved it into the existing results adapter and reran; no gate weakening.
- `git diff --check`: clean.
- PASS in locally demonstrable scope. Final E2E, all private plugin deployment smokes and final UI audit remain separate gates.
