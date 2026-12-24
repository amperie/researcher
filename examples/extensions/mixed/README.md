# Two independent providers in one campaign

Requires the installed stdlib SDK, a Python interpreter and Node on PATH.
No npm or pip dependencies are needed by the providers.

```sh
python examples/extensions/mixed/check.py
```

`sample.py` produces eight values using a configured numeric seed.
`report.js` consumes the normal state patch and returns a summary plus the
existing v1 `_view.metrics` shape; the Node manifest opts into the strict
`researcher/view/1` contract while the sampling provider retains legacy v1
behavior. No renderer code is supplied. The check
preflights both manifests, runs only step 1, resumes step 2, verifies the
mean independently, repeats the completed resume (no extra execution), and
inspects the reproducibility attempts. If intentionally changing a source
file under strict mode, use a new journal; do not edit a live provider to
"fix" a pending effect.

Try removing `summarize` from a copy of the Node manifest: strict campaign
preflight must reject the missing method before starting either executable.
Use a temporary copy for all negative tests.
