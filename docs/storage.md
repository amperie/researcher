# Local runtime storage

Explorer discovers historical saved records directly from MongoDB on the
configured connection. By default it reads the `researcher` and
`researcher_results` databases. Set `RESEARCHER_HISTORY_DATABASES` to a
comma-separated list in the Explorer service environment to select other
databases. The account needs collection-list and read access. Discovery
recognizes `experiments`, `memory`, `memory_records` and collections ending
in their underscore-prefixed names. It lists experiment result documents and
saved pipeline or experiment memory records under their stored profile names.
These records open read-only without installing a profile. Snapshot-only
documents are excluded. The saved-record listing retains its 500-row limit.

To redirect SDK journals and Explorer data, create ~/.config/researcher/storage.json
in the account running both processes. Use absolute directory paths, for example

    {"/work/framework/dev": "/private/project/runs"}

The first matching directory wins. Relative inputs resolve from the working
directory. Explicit paths outside the configured tree and shell redirects
are unaffected. Stop writers and move existing data before switching.
Restart services after configuration changes.

## Repository checks

CI scans the Git index. Set the GitHub Actions repository variable
PRIVATE_IDENTIFIER_HASHES to space-separated length:digest entries.
For each restricted term, lowercase ASCII, remove everything except a-z and
0-9, then use the normalized byte length and SHA-256 hex digest. Keep the
original terms outside the repository. Hashes can be guessed for short terms.

For a local check, export the same variable and run
`python -I -S tools/check_boundary.py`. Rejected entry numbers correspond to
`git ls-files` starting at 1. Runtime files are blocked. Review any necessary
binary assets before adding their exact SHA-256 hex digests to the optional
APPROVED_BINARY_HASHES variable, separated by spaces. This check covers the
current snapshot only and cannot identify all proprietary logic.

## Canonical experiment results and tracking

For a graph invocation carrying a checkpoint origin, the canonical trial key
is a deterministic digest of the profile, the original checkpoint run ID and
the provider's experiment ID. The raw provider experiment ID and any
provider-defined `record_id` are unchanged; `canonical_record_id` is additive
on the result. A resumed revision retains the accepted original checkpoint
association. Independent runs with the same provider experiment ID get
separate records. Existing unscoped Mongo documents and their IDs are left
intact. Exact IDs are preferred for lookup; an ambiguous new legacy alias is
not resolved arbitrarily. Result memory for workflows with a configured
`store_results` stage is published only when that stage accepts the canonical
result; checkpoints retain provisional and rejected attempts for diagnosis.

New managed Mongo writes include the canonical evidence, its hash, and the
tracking projection intent in a single atomic document. For local result
storage, `scoped-results.db` is the authoritative SQLite ledger;
`results.jsonl` remains an append-only compatibility projection.
`LocalExperimentStore(profile, folder).inspect(canonical_record_id)` reads
the exact stored evidence. The JSONL line is an as-exported snapshot: a later
operator reconciliation does not rewrite an older line. Stop writers and
back up both files before repairing a malformed JSONL line. Existing JSONL
rows are never migrated automatically.

Tracking is deliberately not a distributed transaction. One publisher claims
a pending intent before creating a run. A timeout, lost response or crashed
publisher can leave `unknown` or `running`; neither is permission to replay.
The destination digest binds the configured MLflow URL and experiment, and
new framework-created MLflow runs carry the tag `researcher_record_id`. Inspect
the original destination for that exact tag, quiesce all old publishers, and
verify that the matching run contains the expected evidence. Then the
operator may attach it using
`ExperimentStore(profile).resolve_tracking(mongo_document_id, target=stored_target_digest, run_id=verified_run_id, confirm=True)`
(or `LocalExperimentStore(profile, folder).resolve_tracking(canonical_record_id, ...)`).
No automatic recreation occurs even if the operator finds no match. A fresh
trial ID is an explicit new execution. Historical direct storage calls retain
the v1 behavior and do not provide these stronger managed guarantees.

### Durable memory projections (default Mongo store)

Set `RESEARCHER_DISABLE_CHROMA=1` for a campaign process to keep Mongo memory writes active while Chroma is offline. New vector deliveries are recorded as deferred. Unset the variable and explicitly reconcile the deferred vector projections when the original service is available again.

The canonical record is committed first, with a private version-1 projection intent and revision in the same Mongo document. Both fields are hidden from public document reads. The canonical record's original record ID is retained, old documents are read as legacy records, and no startup migration or replay runs automatically. The stable BSON source hash, plan hash, generation, attempts, error/status per target, and actual derived graph payload (including the materialized KG override) are persisted. Vector metadata includes the source hash and generation. Custom projection overrides are retained exactly for replay; graph canonicalization is materialized and committed before graph write. A graph build that failed before materialization may need to rerun its canonicalization on explicit repair.

Statuses: pending, running, completed, failed, deferred (adapter unavailable/disabled). Graph's default noop is deferred, so enabling a real graph adapter can bind and deliver it later. Identical completed deliveries are no-ops; unfinished identical deliveries report a conflict/pending error rather than replay silently. Independent targets and batch records are attempted separately; a failure still raises after the other targets/records had a chance to persist. Canonical evidence remains readable after projection errors.

`MemoryService.projection_status(record_id)` reads diagnostics, including a retained tombstone. `reconcile_projections(filters=None, limit=1000, dry_run=True, include_legacy=False, rebuild_completed=False, recover_interrupted=False)` defaults to a read-only inspection of actionable intents before the limit. Explicitly set `dry_run=False` to perform idempotent repair. `recover_interrupted=True` is an operator assertion that the previous writer and any effects from failed/disconnected requests are quiescent; it is required before retrying an interrupted owner or a potentially ambiguous sink failure. Owners do not expire. Stop old writers before using this tooling. No automatic retries, timers, leases or background reconciliation occur. Operators pace/limit explicit reconciliation; an unavailable destination remains failed/deferred.

`include_legacy=True` explicitly creates missing intents from old canonical records; `rebuild_completed=True` includes completed records to refresh derived data using their exact preserved plans. `repair_projections(filters, limit=...)` remains the compatibility explicit full-repair entry point and returns a count; it refuses unresolved owners/ambiguous failures and instructs operators to reconcile. `rebuild_graph_from_documents(..., reset_first=True)` performs per-record graph rebuild unless `confirm_quiescent=True` is explicitly supplied. A confirmed reset requires an entire known domain with no partial filters and a sufficient limit; all canonical graph intents are marked pending/owned before reset. A reset failure leaves durable unresolved intents. No automatic global reset.

`delete_record(record_id)` creates a durable tombstone first, then deletes vector/graph projections. Canonical content/intent are retained for evidence. Ordinary writes, reads, search/reuse, and graph results of known deleted records do not resurrect them. A failed delete leaves an explicit repair intent. Public scoped Mongo `get(raw_experiment_id)` can resolve a uniquely matching historic experiment-result metadata alias only if no exact ID exists; multiple matches (including tombstones) fail closed. Alias reads do not alias writes, deletion, or reconciliation.

Search marks record provenance and projection status; managed stale vector hits are excluded by default (explicit `include_stale=True` for diagnosis). Legacy vector fallback still works and is marked unverified/missing or unavailable rather than canonical. Search bounded-overfetches filtered hits; complete filtering at the vector backend is not guaranteed for arbitrary nested expressions. Domain-conflicting vector metadata is rejected. Structured canonical queries continue to return normal records.

The guarantee is single-document persistence with compare-and-set fencing among cooperating writers and stable idempotent sink IDs, **not** a distributed transaction across Mongo, Chroma, Neo4j or remote model providers. Do not mix old writers or mutate journal fields directly. Unknown journal versions, source/plan hash mismatch, duplicate historical record IDs, and changed destination bindings require explicit operator inspection. Default vector/graph destinations are bound to their configured identity; a change of an established destination is a migration, not a safe replay. Custom adapters should implement a stable `projection_identity` property if their destination may change. Legacy provider-supplied record IDs remain unchanged; configured profile-specific vector collections and graph domain namespaces/IDs must avoid historic cross-profile ID collisions (no automatic global re-key). Existing custom three-method MemoryDocumentStore extensions remain valid; without an explicit durable journal capability the legacy persistence/repair behavior is retained, and diagnostic reconciliation or safe tombstones raise NotImplementedError rather than claiming durability. The actual Mongo/Chroma/Neo4j deployment was not contacted; tests use disposable mongomock and in-memory projection sinks.

### Artifact byte integrity, durable spool, and cleanup

The legacy filesystem/S3 URI, artifact ID and object key remain unchanged on successful publication. The profile setting `storage.durable_spool: true` opts into retained local delivery evidence; existing profiles remain opted out (direct writes cannot promise replay after an outage). Spool manifests carry the expected SHA-256, size, immutable evidence identity and destination identity (backend + registry). Custom durable adapters must define a stable `storage_identity()` distinguishing physical destinations; it must not change with ordinary operations. Do not redirect pending intents to another destination. Direct file publication snapshots and checks source bytes before upload; filesystem writes are atomic.

`ArtifactStore.pending_projections()` or `flush_pending(dry_run=True)` lists pending/failed intents and attempt counts without upload; `flush_pending(respect_backoff=True)` attempts eligible retries, and ordinary `flush_pending()` is an explicit immediate retry. Retry uses the same object key; persisted upload acknowledgement prevents repeat upload after metadata-only failure. Worker/process-local filesystem spool uses shared advisory locking (all producers/flusher processes must share the same spool root on locking-capable storage). No globally distributed exactly-once guarantee. Interrupted/network-uncertain object uploads can be repeated at the same key. Legacy spool manifests without destination signatures remain deliverable for migration; new ones are bound. Do not delete lock, receipt, or tombstone folders while there may be retries.

`ArtifactStore.resolve(ref_or_id)` returns an additive view; canonical registry wins, verified pending local spool can supply local evidence, and an offline registry can fall back to a completed receipt labeled `spool_receipt`. A receipt is prior delivery evidence, not current byte availability. Cached legacy URIs are not silently offered as current if registry evidence is missing; historical refs are left untouched. `ArtifactStore.verify(ref_or_id)` explicitly hashes observed bytes (actual streamed S3 object, never ETag); status `verified`, `pending` (local bytes verified, remote delivery not established), `corrupt`, `missing`, or `unverified`. Missing legacy expected hashes remain unverified; verification never fabricates them. A backend/config destination change is unverified. Explorer artifact lookups resolve canonical metadata by artifact ID and preserve profile isolation.

Orphan maintenance now protects pending spool intents/keys, memory references, canonical scoped and legacy result references (local SQLite/JSONL or Mongo), and standard profile checkpoint/history snapshots, including nested artifact IDs. Invalid or unavailable authoritative scans disable destructive cleanup; metadata delete failure prevents deleting its blob. Explicit deletion fences completed spool receipts with retained local tombstones. Untracked keys remain diagnostic, not delete targets. Stop all writers and flushers for the affected profile before scanning and deleting; the scan/delete operation is not an atomic cross-backend transaction. Arbitrary user-exported/custom-provider references outside configured canonical storage and standard checkpoints cannot be inferred; keep those IDs referenced in canonical data or exclude them from cleanup. No production cleanup was run during verification.
### Workspace history cache and optional cursor

The default `GET /workspace/runs` and `?live=true` wire formats, IDs,
provider dispatch and legacy row order are unchanged. Optional
`GET /workspace/runs?limit=100` returns `runs`, `alerts`, and
`next_cursor` (null when exhausted). Pass the opaque cursor with the same
live mode on the next request. The limit must be 1–500; malformed or
cross-mode cursors and cursors without a limit return HTTP 422. Optional
pages sort descending by the existing `last` string and ID, with row content
and occurrence tie-breaks. Provider dates are not normalized, so chronological
ordering assumes their usual comparable ISO timestamps. Cursor pages are a
live keyset view, not a consistent snapshot across requests: changes to
rows or identical duplicate occurrences can affect later pages. They page
the current legacy feed (including its existing execution queue cap), not
an unlimited database/provider result. All source rows are still gathered
and sorted before paging. No UI change is required.

The process-local history index caches at most 12,000 entries / 64 MiB
of raw JSON input (actual Python heap overhead can be larger). Each query
still enumerates current profile history files and checks device, inode,
size, mtime_ns and ctime_ns. Stable unchanged files avoid parsing; files
changed during read get one bounded retry; stable malformed files are
negatively cached, transient I/O failures are not. Deleted files are
evicted and caller-owned copies cannot mutate the cache. The files remain
authoritative; there is no migration, background writer, or persistent
index. Large files beyond the cache budget remain readable but are not
retained. Oversized working sets may see eviction and repeated parses.
Cold scans cost extra metadata checks; warm repeated scans gain the most.
Process-local caches are independent, and filesystem metadata must reflect
ordinary file changes.

Measured with disposable 3,000 history JSON files / 500 distinct families,
five alternating old/new reads of the same fixture in one process (all
grouped results asserted equal; baseline commit 67b1433). Legacy versus
indexed: 15,000 vs 3,000 JSON parses; median 194.53 vs 47.76 ms, warm
median 196.27 vs 47.60 ms, cold 194.53 vs 250.03 ms. Local timings are
workload/host dependent; this is not production latency or a whole-API
benchmark. No live storage or provider was accessed.

A later repeated measurement after the final validation/tie-break change:
legacy median 229.85 ms, indexed 49.81 ms; warm 172.51 vs 48.31 ms;
cold 247.01 vs 298.06 ms; parse counts unchanged. To reproduce an indexed
measurement, run `python -m tools.benchmark_history` in the repository root.
Use the same script on a separate baseline checkout for a local comparison.
The script uses temporary fixture files only, disables runtime remapping for
the benchmark, and asserts all query results are complete and equal.
