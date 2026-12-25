# Local CPU plan, worker, and reducer

```sh
python examples/extensions/batch/check.py
```

This uses only the installed SDK and one local CPU. The host entry in
`hosts.json` intentionally has `cwd: "."`; the check changes the controller's
working directory to this starter before invoking the SDK. Running the
campaign manually requires the same working directory or an explicit absolute
host CWD. The scheduler starts the worker in its host environment, substituting
`{python}` with the controller's Python for this local host. The worker's final
line is a nonempty JSON object; earlier lines are logs.

The provider plans one job, the framework starts and observes it, and the
reducer uses the recorded output. The second ordinary step returns the
view. The check runs the scheduled step, resumes the view step, checks the
seeded result and verifies the completed resume. Both journal and sibling
`.jobs` paths live under a temporary directory. No external processes are
left running intentionally. Keep both paths when managing a real run.

A new physical backend is infrastructure, not a method in this provider.
See [scheduling](../../../docs/scheduling.md) and
[execution extension boundaries](../../../docs/extensibility/execution.md).
