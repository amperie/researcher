# External authoring starters

All providers in this directory are independent executables: they use
only Python's standard library or Node's built-in modules. They do not
import Researcher internals. The small `check.py` scripts are controller
clients of the installed public SDK. Each creates disposable local state.

| Starter | What it proves |
|---|---|
| [mixed](mixed/README.md) | Python → Node v1 protocol, campaign run/resume |
| [stage](stage/README.md) | Profile-local typed stages, namespaced output and verified snapshot resume |
| [batch](batch/README.md) | One local CPU job, durable job plan/reducer and resume |
| [domain](domain/README.md) | Domain adapter positional bridge and memory-record hook, local canonical graph persistence |
| [semantic](semantic/README.md) | Optional semantic presentation, strict offline validation, four read-only views and original Explorer methods |
| [semantic-cleanroom](semantic-cleanroom/README.md) | Independent AI-authored external provider, explicit scientific comparison, strict negative checks and no frontend code |

Install the SDK in an isolated environment first. From the framework checkout:

```sh
python -m venv .venv-examples
. .venv-examples/bin/activate
python -m pip install .
python examples/extensions/mixed/check.py
python examples/extensions/batch/check.py
python examples/extensions/stage/check.py
python examples/extensions/domain/check.py
python examples/extensions/semantic/check.py
python examples/extensions/semantic-cleanroom/check.py
```

Node must be available on PATH for the mixed starter. No GPU, SSH, online API,
remote database or credentials are required by these tests.

For the optional graph runs, install the graph extras (see
[setup](../../docs/getting-started.md)) and use the exact local-only CLI
instructions in the respective README. Copy the provider files to a separate
project when authoring a real extension; copy [AGENTS.md](AGENTS.md) and
[CLAUDE.md](CLAUDE.md) into that project's root. Do not move a real provider
into the framework package as an integration shortcut.

Before extending a starter, read the matching
[extension guide](../../docs/extensibility/index.md), and run the same positive
and intentionally invalid contract checks on your new provider.
