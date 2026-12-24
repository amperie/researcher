# Memory and artifact contracts

The canonical evidence record, not an embedding or graph cache, is the
authoritative source. Providers supply normal JSON records with stable
record_id, domain, kind, object_type, object_key, object_role, schema_version,
title, summary, content, metadata and lineage. See the canonical model and
[storage guarantees](../storage.md). Choose a namespaced stable record ID
for entities you own; do not reuse an experiment key across independent
runs. Do not spoof checkpoint lineage or the private projection fields.
A provider can return typed records using build_memory_records, plus
semantic entities/relations, custom projection data where supported.
Let the framework persist and reconcile its canonical records. Do not
write directly to shared Mongo/Chroma/Neo4j/MLflow tables or mutate
another provider's state. Stale/fallback search hits are not verified
canonical evidence.

Backend implementation is a separate framework-adapter extension.
Existing document stores implementing upsert/get/find continue to work.
The default durable Mongo adapter additionally owns compare-and-set
projection intents, and the vector/graph sinks must support idempotent
upsert/delete by ID. Custom durable sink adapters need stable destination
identity; do not silently redirect a pending intent. The operator repairs
pending/unknown/deleted projections via documented explicit dry-run/
reconciliation. Do not clear, reset or regenerate the original stores.

Large payloads belong in the artifact store. Return opaque artifact IDs
and expected hashes when available; never claim a missing hash is verified.
The filesystem/S3 paths and historical URI remain stable, and resolution
via the canonical catalog takes precedence over cached pending URIs.
Custom artifact backends implement put_file/put_bytes/list_keys/delete
and metadata adapters implement put/get/find/delete. Durable delivery
requires a stable storage_identity; checksum verification requires a
supported fingerprint capability. Use the existing SDK/graph helper
rather than reading provider files through arbitrary Explorer paths.
Test missing bytes, duplicate delivery, interrupted upload, metadata
outage, and legacy reference resolution in disposable storage.

## Provider vs infrastructure tests

The [domain starter](../../examples/extensions/domain/README.md) calls
`build_memory_records` via an actual independent subprocess and verifies
the returned observation's scope and data before any persistence. The
optional local-only graph run persists canonical experiment evidence in
disposable local SQLite/JSONL and local tracking. Default durable projection
status/reconciliation and artifact adapters are framework-owned interfaces;
external providers must not create or mutate projection intents or use a
raw store as a private extension API.

See [storage](../storage.md) for `projection_status`, dry-run
`reconcile_projections`, ambiguity, tombstones, destination binding,
artifact integrity and explicit recovery. Test a custom document or artifact
backend in a reviewed framework adapter project against the stated protocol,
with injected failures in separate targets and disposable copies. A legacy
three-method document store remains supported, but lacks the durable default
guarantees unless it explicitly supports the journal capability. No fake
durability claims are permitted.
