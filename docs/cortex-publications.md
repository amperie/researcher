# Researcher publication interface for Cortex

## Scope and ownership

Researcher owns scientific interpretation and publishes approved domain records. Cortex synchronizes those records, reconciles lineage and suggests connections. It must not read Researcher databases, import private modules, scrape Explorer or invoke a campaign. Use a separate read-only service with no execution routes. Existing SDK, CLI, journals, providers and Explorer remain compatible.

## Delivery and gates

1. Implement a dependency-free publication store and SDK. Test snapshot pagination under concurrent writes, idempotent refresh, stale revisions, history and removal. Sweep malformed inputs and isolation before continuing.
2. Build producer-side backfills from committed journal steps, enrolled scientific states and curated domain records. Check resume, partial reads, collisions and secret exclusion. Sweep real fixture data and failure paths.
3. Add a separate authenticated HTTP service and SDK client. Test scoped access, cursor replay, unavailable data, revocation and exact resolution. Sweep authorization and response parity.
4. Exercise a complete local campaign, refresh, HTTP snapshot, incremental sync, correction, withdrawal and replay with a real temporary server. Run dependency-free and full graph suites, coverage, static and dynamic sweeps. Do not deploy or mutate production sources.

## Contract v1

One binding is an instance and dataset with a dedicated private SQLite publication index. Use separate datasets for different authorization boundaries. The operator enrolls only approved material. Never index raw journal state, private reasoning, credentials, prompts, arbitrary metadata or artifact bytes. The serving process needs read access to the index and its scoped token configuration only. Keep database and source credentials in the producer process.

Use stable opaque IDs within each type. Identity includes instance, dataset, type and ID. Preserve IDs when moving storage. Record campaigns, runs, committed states, measurements and artifact references separately. Support owner-curated investigations, hypotheses, decisions, findings and paper references. Never promote a state to a finding automatically. Preserve run attempts, step, configuration, protocol, dataset, units and uncertainty when known. Missing fields are unknown. Qualify tracker runs by tracker identity. A reference to a measurement is not an independent replication.

Each event has a monotonically increasing revision in its binding, operation, object type and ID, source effective time when supplied, observation time, assertion status, typed fields, evidence locators and typed relationships. The event ID includes the index generation and revision. Immutable historical upserts remain resolvable after corrections. Withdrawal removes access to the object's earlier content. Visibility loss invalidates earlier cursors and requires a fresh authorized snapshot. Consumers must reconcile membership, purge revoked projections and recheck grants at citation time. Do not use this interface for deletion of retained backups.

### Reads

- Describe exposes authorized bindings, supported types, policy, freshness and protocol version.
- Snapshot enumerates the latest visible version of each object at a fixed watermark. Page through to completion before reconciling absences. Start changes at that watermark even if the last page is empty.
- Changes returns ordered events after an opaque checkpoint. Persist records, downstream invalidations and the next checkpoint together. Replay by binding and revision. Restart snapshot on cursor invalidation. Never substitute an empty dataset for a failed read.
- Resolve takes type, ID and exact revision. Return only that authorized revision. Relationships travel with the object and point to typed identities inside its binding. Resolve targets independently. An absent target remains unresolved.

Use authenticated cursors bound to index generation, dataset, policy and operation. Upserts and withdrawals are atomic. Fail closed on bad input. Do not infer removal from a failed or partial scan. Explicitly withdraw records or replace an authoritative inventory after verifying completeness. Replaying unchanged input must produce no new events. No offline read can prove current upstream access. The producer must withdraw protected records or revoke serving grants before removing upstream access.

## Migration

Backfill into a fresh binding. Compare document IDs, phases, campaigns, tracker links and configured metrics with the legacy importer. Compare journal steps against committed snapshots including resumed steps. Validate representative absent metrics, failed runs and removed records. Shadow the initial snapshot and subsequent changes, compare current projections at the same cutoff, then switch one binding at a time. Keep the old projection only while authorized. Never silently reopen database access. Version breaking changes under a new API major. Keep historical locators or explicitly report unavailable evidence.

## Operator guide

The SDK imports from `researcher.publications`. The producer CLI runs in a trusted Researcher checkout or installed wheel. Use Python 3.12+. Journal and curated inputs, local reads and the remote client use the standard library only. The scientific reader requires PyMongo. The HTTP server runs from the checkout with the graph extra. It is a separate process from Explorer.

### 1. Enroll a source

Keep a private operator JSON file per binding. Use absolute paths, an existing private parent directory, stable identifiers and one writer per index. An example for a committed journal is shown below.

```json
{
  "path": "/private/study.db",
  "instance": "lab",
  "dataset": "study",
  "source": {
    "kind": "journal",
    "path": "/private/trial.db",
    "campaign": "study",
    "run": "trial-01",
    "attempt": "1",
    "metrics": {"linear": {"unit": "MAE", "split": "held-out"}}
  }
}
```

Use the same campaign, run and attempt identifiers on resume. Use a new attempt for an independent retry. A committed step is evidence of step completion only. No provider is executed. Only explicitly enrolled numeric observations from the provider's step metrics are published. Keep metric names and units aligned with the actual provider contract. Configuration digest is optional.

For an owner-administered scientific collection use a separate index and substitute this source object.

```json
{
  "kind": "scientific",
  "database": "example",
  "collection": "published_states",
  "profile": "study",
  "uri_env": "RESEARCHER_SOURCE_URI",
  "tracker": "lab",
  "metrics": {"test.score": {"unit": "ratio"}}
}
```

The profile filter is exact. Only use `"dedicated": true` without a profile for a collection exclusively approved for this binding. Tracker names select a field under `mlflow` and must be stable tracker aliases. State locators retain the original approved ID. Phase and campaign use public identifiers. A missing phase, malformed metric, conflicting run ownership or failed read aborts the whole refresh. No run, decision, finding or success status is inferred from a missing field. Metric names may include literal dots.

For other owner-reviewed types use `{"kind":"curated","path":"/private/approved.json"}` with an array of objects produced by `record`. The same helper lets a domain adapter call `Publisher.publish` directly. Only supply approved values, including text, locators and IDs. This type allowlist cannot identify sensitive information inside an otherwise valid sentence. Publish artifact references with their digest and a source-owned opaque locator. The feed resolves the published record, never arbitrary files or executable links.

```python
from researcher.publications import Publisher, record

writer = Publisher("/private/reviews.db", "lab", "reviews")
proposal = record("hypothesis", "h1", {"statement": "A narrower window reduces error."},
                  status="proposed", locator="review-1")
writer.publish([proposal])
```

Refresh after a successful publication or from the operator's existing scheduler.

```sh
python -m researcher.publication_sources /private/study.json
```

Default refresh only upserts. Use `--complete` only for a complete authoritative inventory of that binding. It withdraws all omitted IDs and removes their history from the feed. Do not run it against a filtered subset or a changing collection without a verified consistent source snapshot. For individual deletions use `writer.publish([], withdraw=[("hypothesis", "h1")])`. To invalidate all old checkpoints after visibility changes, also set `revoke=True`. This flag does not replace revoking the consumer grant. Capture `writer.watermark()` before backfill and pass it as `expected` when publishing to reject stale batches.

### 2. Configure a read-only grant

Generate a distinct random token per consumer and binding, e.g. `secrets.token_urlsafe(32)`. Deliver the token privately to the consumer. Store only its SHA-256 hex digest in the grant file. Get the generation from `Feed("/private/study.db").describe()["generation"]` after the first successful refresh. The following placeholders must be replaced.

```json
{
  "grants": [
    {
      "sha256": "TOKEN_DIGEST",
      "instance": "lab",
      "dataset": "study",
      "generation": "INDEX_GENERATION",
      "path": "/private/study.db"
    }
  ]
}
```

Set `RESEARCHER_PUBLICATION_GRANTS` to that private file. Run the dedicated service locally with `python -m uvicorn web.publications:factory --factory --host 127.0.0.1 --no-access-log`. Use a separately secured TLS endpoint for remote access. Never expose the workspace service with this credential. Replace grants atomically. Each read requires exactly one matching entry, and each index read verifies its binding. Removing a token blocks subsequent requests. On loss of authorization Cortex must invalidate all dependent access, including cached answers. Source permissions are operator-managed at dataset granularity. No implicit upstream access polling occurs.

### 3. Read and synchronize

Use GET under `/v1/publications/` with an Authorization bearer header. Each token describes one binding. Use separate authenticated clients for different datasets. The public event schema is available through `researcher.schema("publication-v1")`. The versioned schema covers event shape. The SDK additionally validates identity, field semantics, finite numbers and dates.

| Path | Query | Result |
|---|---|---|
| describe | None | Version, binding, generation, policy, supported fields, operations, history and refresh times |
| snapshot | Optional cursor and limit | Visible upserts ordered by revision at the pinned watermark |
| changes | Required cursor and optional limit | Ordered upserts and withdrawals through the pinned watermark |
| resolve | kind, id, revision | One exact event. Missing, withdrawn or mismatched references return 404 |

Page limits range from 1 to 200, default 100. Parameter errors return 422. A missing or rejected grant returns 401 or 403. Invalidated or wrong-operation cursors return 409. Configuration or index outages prevent successful reads. Do not treat them as empty results. SDK errors include PermissionError, InvalidCursor, LookupError and OSError. Use the advertised major version before sync.

```python
import os
from researcher.publications import Client

api = Client("http://127.0.0.1:8000", os.environ["PUBLICATION_TOKEN"])
binding = api.describe()
page = api.snapshot()
while True:
    for event in page["items"]:
        print(event["event_id"], event["operation"])
    if page["complete"]:
        break
    page = api.snapshot(page["next"])
checkpoint = page["checkpoint"]
delta = api.changes(checkpoint)
```

The loop illustrates pagination only. Production consumers must transact each page and continuation together. Follow `next` with the same operation until `complete`. Only a completed page supplies the next changes checkpoint. An empty delta is valid. Page completion applies to the published index, not upstream coverage. `checked` is the last successful refresh and `last_complete_inventory` is null until a verified replacement. A snapshot cursor invalidated by withdrawal requires restarting the snapshot. Change consumers receive tombstones. If the policy changes, discard stale checkpoints and reconcile a new snapshot. A re-created index gets a new generation and requires explicit re-enrollment.

### Limitations and qualification

The producer reads a batch into memory before committing it. This first version targets bounded research datasets. Only explicit refreshes advance the feed. The service does not discover arbitrary databases, infer domain meanings from unregistered fields, run a scheduler or serve raw artifact bytes. Backups and filesystem retention remain under operator control. Test with temporary data using `python -m pytest -q tests/test_publications.py tests/test_publication_sources.py tests/test_publication_api.py`. The wire test launches a loopback server with a temporary grant and the bundled example campaign.
