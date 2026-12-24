# Provider and campaign authoring

The base SDK can run a Python, Node, compiled or other executable. Read **one**
UTF-8 JSON request from stdin (until EOF). Write **one** response JSON to
stdout; diagnostics must go to stderr. The executable cwd is the directory of
the manifest. `{python}` means the controller's Python; use an absolute
interpreter or launcher for your provider's separate environment.

Minimal manifest (choose your own method names):

```json
{"api":"researcher/1","command":["{python}","worker.py"],"methods":["measure"],"timeout":30,"recovery_policy":"reconcile","view_contract":"researcher/view/1"}
```

The controller sends:
```json
{"api":"researcher/1","method":"measure","params":{"state":{"input":3},"config":{"seed":31},"step":0,"campaign":"opaque-campaign-digest"}}
```

A valid response:
```json
{"api":"researcher/1","result":{"measurement":6,"_view":{"title":"Held-out score","metrics":{"score":6},"presentation":{"title":"Score","guide":"Higher is better.","unit":" points"}}}}
```

The SDK merges result as a shallow state patch; the next step receives all
committed state except transient `_view`. Do not mutate application-owned keys
or embed long logs, model weights, credentials or large datasets. Return stable
artifact references, typed observations and a concise explanation.

```python
from researcher import Plugin, inspect_campaign, validate_provider, run, journal_steps
validate_provider("provider.json", required_methods=["measure"])
assert Plugin("provider.json").supports("measure")
info = inspect_campaign("campaign.json", strict=True)
print(info.key, info.steps)
state = run("campaign.json", "temporary.db", limit=1)
state = run("campaign.json", "temporary.db")
for step, evidence in journal_steps("temporary.db"):
    print(step, evidence.get("_view", {}).get("title"))
```

Equivalent CLI: `python -m researcher campaign.json --db temporary.db`.
Campaign manifest providers are named aliases to manifest paths. Each ordered
step declares provider, method and optional config. Refer to
`examples/extensions/mixed/` to combine Python and Node providers. CLI and
programmatic calls preserve v1 request/response forms. See
[SDK contracts](../sdk.md) for full types and [provider protocol](../providers.md)
for non-campaign capability shapes.

## Failure and retry rules

A nonzero exit or reply with an error reports failure, not a successful state
patch. An elapsed deadline, crash, lost response, or invalid post-effect
response can mean the provider already performed a write. For new providers,
choose `recovery_policy: reconcile`; record external operations using a unique
stable key derived from campaign/step and your own domain record. The
framework does not promise exactly-once external writes. Inspect
`inspect_journal(path).pending` and reconcile side effects explicitly before
manual replay; never skip the reservation by opening another journal unless
you deliberately intend an independent execution.

Use the same campaign and journal to resume committed evidence. Changing
provider manifest locations or campaign spec changes identity. See
[reproducibility and correlation](../sdk.md) for optional input comparison and
worker evidence. No client should require a field merely because it appeared
in the most recent version.
