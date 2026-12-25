# Scheduled campaign steps

A normal SDK step calls one trusted executable. A scheduled step adds a `reduce` method and the campaign names a local `hosts` JSON file. The installed SDK includes the scheduler, SQLite queue and process guard. No web service is required.

```json
{
  "api":"researcher/1", "hosts":"hosts.json",
  "providers":{"experiment":"provider.json"},
  "steps":[{"provider":"experiment","method":"plan","reduce":"collect","config":{}}]
}
```

Example hosts file

```json
{"lab":{"cwd":"/opt/project","cpu":true,"python":"/opt/project/.venv/bin/python"}}
```

The plan method receives normal step parameters and a journal-specific `run_id` that survives restarts. Return the following result inside the standard reply envelope.

```json
{"jobs":{"sample":{"host":"lab","device":"cpu","argv":["{python}","worker.py"],"timeout":900,"retries":1}}}
```

Each worker writes a nonempty JSON object on its last line. Earlier lines go to its log. The reducer receives the original parameters and `outputs` keyed by job name, each containing `host`, `device` and `output`. Return an ordinary state patch with optional `_view` evidence. Use another step for publication so failed uploads can resume independently.

For a GPU host omit `cpu`, set `device` to `gpu` and specify `min_free_mib` on the job. The scheduler checks utilization and allocated memory, obtains a UUID lock and rechecks the device. Optional `lock_dirs` lists other cooperating schedulers' lock directories. For a remote Linux machine add `ssh` (user@host), `identity` (local key path), `python` and an absolute remote `cwd`. The project and environment must exist on that host. The guard is streamed over SSH. Only trusted manifests, providers and hosts should be used. Keep credentials out of job arguments, worker outputs and logs.

Each journal owns a sibling `.jobs` directory containing queue state and attempt logs. Reuse both to resume failed jobs and reuse successful results. Start a fresh journal when inputs or worker code change. A busy host waits until available. Timeout covers execution, excluding queue time. Keep the controller running while workers execute. Other queues are never recovered or cancelled by this invocation.

For direct queue clients install the `queue` extra and import `Researcher` from `researcher.execution.sdk`. The optional service uses the graph extra. Existing checkout imports under `core.execution` remain supported.

### Durable queue lifecycle (optional)

The optional queue SDK exposes `owner.backend` as a common execution facade:
`submit(Submit(...))`, `observe(job)`, `report(job)`, `cancel(job)`,
and `recover(job)` (reattach to the existing durable handle without replay).
`resume(job)` is the separate explicit operator decision to replay. `capabilities` describes
which controls the backend owns; only the scheduler claims and completes a
lease. A job handle cannot be used in another queue. Queue and graph runtimes
share the normalized lifecycle without sharing physical worker processes.
Existing `Researcher.submit`, `Job.status`, `cancel`, `resume`, CLI and service
routes remain the v1 public interfaces.

New tasks that can have externally visible effects should opt into
`recovery_policy="reconcile"` in the direct SDK submission or job plan.
After ambiguous failure, controller interruption or unacknowledged cancellation,
the queued task stops in `failed` with `recovery_required=true` and
`recovery_reason`. No automatic replay occurs. Verify external state first;
then an explicit `Job.resume()` acknowledges the decision to replay. A restarted
controller retains its guard quarantine before a new claim. Existing jobs
without this option keep historic retry and controller-restart behavior;
worker guards use heartbeat, host/device locks and process termination, but
neither guard nor queue can atomically certify third-party side effects.
