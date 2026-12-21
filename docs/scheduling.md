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
