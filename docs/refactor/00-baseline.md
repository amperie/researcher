# Phase 0 — Baseline and compatibility perimeter

Base: `a009cdc6956df2b4bb3176f176fa9fb4fa606a4a`. Work isolated on `refactor/compatibility-staged`; checkout only, no deployment or live data writes. Python 3.12, graph/test extras installed locally; Node 24. UI redesign excluded.

## Contract perimeter

- `researcher.Plugin`, `researcher.run(campaign, db, *, limit=None)`, `researcher.bridge.Remote`: `researcher/1` JSON stdin/stdout, declared methods, manifest-relative CWD, `{python}`, timeout, unknown metadata tolerated, shallow state patches, transient `_view`, campaign hash and stable step numbering; batch dispatch and reducer use existing `.jobs` lineage.
- `core.plugins.loader`: legacy module, `get_adapter()` object, remote manifest. Existing provider methods, capability omission/default behavior and `docs/providers.md` remain the reference. `core.execution` shims, `researcher.execution.Researcher`, `Job`, `Submit`, scheduling and dependency lineage are preserved.
- Existing `main.py`, `run_node.py`, `run_campaign.py`, `python -m researcher`, `python -m web` entry points and flags, REST `/v1/tasks`, `/v1/workers`, `/v1/jobs`, job events/actions, Explorer `/api/runs`, `/runs`, `/workspace` and existing artifact routes. No auth/bind changes. History, journal evidence/identity, snapshots and existing record envelopes remain readable.
- Added subprocess wire/shallow merge/remote invocation and route/signature characterizations. No new application behavior. Replaced incidental CPython `test` module reference with an explicit synthetic legacy test module; fixes a pre-existing fixture failure with a stripped Python distribution. The OpenAPI route check accounts for FastAPI lazy routers.

## Evidence

- `python -S -m unittest discover -s tests -p test_sdk.py`: 5 passed.
- `python -S -m researcher examples/mae.json --db dev/journals/example.db`: completed three trials.
- `.venv/bin/python -m coverage run -m pytest -q tests navigator` and `coverage report --skip-covered`: 317 passed, 81.82% combined branch/statement coverage (fresh baseline; prior audit 81.81%). The first attempt had the two fixture/route test failures described above; rerun green. Coverage report automatically combined parallel shards.
- `python run_campaign.py --help`, `node --check web/static/workspace.js`, `node --check web/static/records.js`, `node --check navigator/browser_test.mjs`: passed.
- Browser smoke: real standalone Chromium 158 against independent archive of base HEAD and offline MAE journal, desktop and mobile list/detail, trial metrics, artifacts, timeline, error states and disabled destructive actions; passed. No screenshots retained.
- Repository boundary check **NOT VERIFIED**: private CI policy hash variables absent; CI must run unchanged with configured policy. No substitute policy generated.
- Deployed provider repositories, credentials, private profile configs, Mongo/Neo4j/vector/SSH/Ray worker services and production histories **NOT VERIFIED**. Local legacy/remote/batch and store test fixtures available; not a certification of deployed integration. No representative production performance measurements available.

## Independent sweeps

A (static): inventoried public signatures, routes, v1 packets, configuration, queue transitions, lifecycle callbacks and persistence. Found max-only metrics and invalid values; blocked descendants; falsely completed early graph; profile checkpoint overwrite; journal and claim locks across external execution. B (dynamic, unmodified archive): reproduced loss/missing/non-finite ranking, cross-run overwrite, blocked descendants, SQLite lock under slow concurrent callers, document committed before projection failure. Independently reproduced successful real browser offline smoke. Findings are implementation targets, not baseline regressions. No app fixes in this phase.

Gate: local compatibility baseline established, green suite. External production verification and private CI boundary check remain open release blockers. Phase rollback is test-only revert. No migrations or UI changes.
