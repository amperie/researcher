# Researcher

Run a local experiment, compare it with a baseline, inspect the evidence and resume a partially completed campaign. Python 3.12+ is sufficient for the CLI and SDK. No keys, external services or installed plugins are needed for the two included campaigns.

## From a checkout

```sh
python -m researcher examples/mae.json --db dev/journals/example.db --limit 1
python -m researcher examples/mae.json --db dev/journals/example.db
python -m researcher examples/rmse.json --db dev/journals/rmse.db
```

Both examples fit a straight line on 80 synthetic samples and compare it with a constant on 120 independent samples across three seeds. They measure mean absolute error and root mean square error respectively. The review step records a follow-up question. Each database holds one campaign. Use a new database for a new run.

## From another project

Install the SDK with `python -m pip install /path/to/researcher`. The wheel includes the SDK and CLI. The optional graph, explorer, example campaigns and developer tools run from a checkout.

```python
from researcher import run
result = run("/path/to/project/campaign.json", "evidence.db")
```

Non-Python clients can start the CLI and read the JSON result on stdout. See [the wire contract](providers.md) for writing a provider in any language or attaching existing code.

## Standalone explorer

The explorer serves the UI and API in the same process. It queries the configured stores directly. Use `RESEARCHER_PROVIDER` for graph profiles, `RESEARCHER_PROFILES` for additional profile directories and `RESEARCHER_PRIMARY_EXPLORER` for one evidence provider that owns existing unprefixed study and execution IDs. Additional providers use namespaced IDs. Set `RESEARCHER_JOURNALS` to the campaign journal directory or an empty string to omit local journals. Optional `RESEARCHER_UNASSIGNED_SOURCE` selects one profile’s document collection for read-only historical pipeline records with an empty domain.

On a Windows machine with a provisioned user-scoped DPAPI configuration at `~/.config/researcher/explorer/connections.dpapi`, use `pwsh -File tools/start_explorer.ps1`. The encrypted payload is a UTF-8 JSON object of environment settings. The launcher defaults to loopback port 8091. Only use `-BindAddress 0.0.0.0` on a trusted network. See [runtime storage](storage.md) for shared evidence paths.

## Optional graph, explorer and tests

```sh
uv venv --python 3.12
uv pip install -e ".[graph,test]"
uv run --no-sync python -m pytest tests navigator
uv run --no-sync python -m web
```

Open http://127.0.0.1:8091 to compare trials, inspect state changes and download evidence. The explorer reads local SQLite journals from `dev/journals` or `RESEARCHER_JOURNALS`. For a browser smoke test, create the example journal above and run `node navigator/browser_test.mjs` with Node 22 and Edge or CHROME_BIN set to your browser executable.

Start an interactive brainstorm from the checkout with the graph environment active:

```sh
python brainstorm.py --direction "What should we test next?"
```

At the brainstorm prompt, type `help` for commands and resume options.

The optional graph CLI is `python main.py --help`. It supports iterative proposals, code generation, validation, execution, memory, director decisions and recovery. Set RESEARCHER_PROFILES to directories of trusted YAML profiles or RESEARCHER_PROVIDER to a manifest that supplies catalog and profile. Run `python main.py --list-profiles` and `python main.py --profile NAME --list-nodes` before starting a graph. Service-backed stages need the credentials and infrastructure specified by their profile.

## Trust and contributions

Providers run as the current user and inherit the environment. Review manifests, executable code, profiles and generated programs before use. Run research that generates code in an isolated environment with limited credentials. Keep the explorer on loopback. Journals and logs may contain sensitive data. Keep them outside source control.

Use synthetic fixtures for tests. Do not commit local configuration, research outputs, credentials or third-party plugins. Report security concerns privately to the maintainer.

See [scheduled campaign steps](scheduling.md) for local and SSH jobs, GPU allocation and recovery.

### Disposable browser regression check

With the graph/test extras, Node 22+ and Chromium available, run
`python tools/run_browser_smoke.py --chrome /path/to/chromium` from the
checkout. If Chromium is a standard executable on PATH, omit `--chrome`.
The helper builds the legacy MAE journal in a temporary directory, isolates
runtime storage and provider configuration, launches an actual loopback
Explorer on an ephemeral port, executes the existing browser smoke and stops
the service. CI runs this check. It does not change normal server settings
or invoke live providers. For a manual new-provider audit, see the
[presentation guide](extensibility/presentation.md).

With sibling checkouts, Researcher automatically lists YAML profiles from
`../researcher-plugins/profiles/`. Explicit `RESEARCHER_PROFILES` directories
win name collisions, followed by `configs/profiles/` and then the sibling catalog.
Run `uv run brainstorm.py --list-profiles` to inspect discovery.
