# Execution authoring

Prefer the standalone provider job-plan interface for batch workers: the
provider emits a job plan, framework selects and owns a durable worker attempt,
then the reducer receives the outputs. Worker processes write a nonempty JSON
object on their final line; other lines are logs. See the exact job, host and
reduce shape in [scheduling](../scheduling.md) and the CPU-only starter
`examples/extensions/batch/`. Start with one disposable CPU worker; do not
submit GPU/SSH jobs until the operator has approved the actual environment.

Direct queues expose `researcher.execution.sdk.Researcher` and a manifest
adapter with `execution.catalog`, `execution.plan`, `execution.accepts`,
`execution.command`, `execution.result`. Each method has a single purpose.
`plan` returns unique stages, `accepts` returns eligibility, `command` returns
a trusted argv/cwd/env/timeout, and `result` returns the recorded output.
Do not claim a worker or manipulate SQLite from the provider: the scheduler
owns claims, leases, retries, cancellation and results. `owner.backend`
provides a common capability-aware facade. Existing SDK job/status methods
retain their v1 behavior. Use `recovery_policy="reconcile"` for any job that
could have externally visible effects. Recover means reattach/observe;
resume means explicit replay. They are not synonyms.

Graph task runners are checkout/framework adapters with common submit,
observe/report, cancel/recover capabilities. Their physical runtime (inline,
local detached process or Ray) determines which operations are supported.
A new physical backend must implement and test the lifecycle contract in
`researcher.execution.lifecycle`, preserve stable attempt identity and reject
unknown or unsupported controls. Never reconstruct process identity from
an unverified PID, assume a transport loss means a task stopped, or retry
an unknown attempt. Changes to this infrastructure need framework review;
normal domain extensions use the existing runners.

## Minimal offline validation

From the checkout with the standard SDK installed, execute
`python examples/extensions/batch/check.py`. This runs an actual local CPU
worker, a real scheduler/reducer, and journal resume, with no GPU/SSH/Ray
requirement. See [the starter](../../examples/extensions/batch/README.md) for
working-directory and temporary-storage details. A backend author should
also exercise cancellation before start and while running, timeout,
interrupted controller recovery, competing submissions, invalid dependency
ordering, and disposal of worker descendants. Unsupported capabilities must
return an explicit unsupported/error outcome rather than report success.
The live remote backend and hardware-dependent controls require separate,
operator-approved tests; passing the CPU starter does not verify them.
